# Changelog

All notable changes to Contour are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and versions follow semver.

## [Unreleased]

### Added

- `contour hook push-guard --event prompt|pre|post`: the review push guard. It counts the pushes one user request spends on a pull request's branch, from git's remote-tracking reflog and a per-session state kept outside the repository: a prompt resets the count, both tool events settle, and a push counts when it brings a (diff fingerprint, full message) pair the old tip lacked on a branch whose open pull request predates the push — which pushes count, case by case, `docs/HOOKS.md` states. Once a session's count has reached `prs.max_pushes_per_request`, a `PreToolUse` command that mentions `git` and then `push` is denied before it runs, judged by `git push --dry-run --porcelain --no-verify` with the same settle code that counts a real push. Only a plain one-line `git push` with allow-listed options (`-u`, `--set-upstream`, `-f`, `--force`, `--force-with-lease`, `--force-if-includes`, `--tags`, `--follow-tags`, `--all`) and a configured remote is read at all; anything else that matches — a `cd`, a pipe, a second command, a URL as the remote, a commit in the same command — is refused unread, and so is any failure of the judgment, because a refusal that cannot be sure still refuses. The answer is `deny`, never `ask`, and every entry point exits 0 with at most one JSON object: the refusal is the JSON, never the exit code. This is the product's first gate: inside a harness the product never refused an agent before, and this past-limit push refusal is its first. The wiring's reach differs by harness — the Claude Code rows guard the sessions of the checkout whose `.claude/settings.json` carries them, while a DSH bundle guards every checkout with a policy under the profile it is added to — and wherever no harness runs the guard, the limit stays a skill rule. The state is one file per session in a per-user directory under the system temporary area (`contour-push-guard-<uid>`, named by user id and refused when the current user does not own it), because hook commands run under file sandboxes whose writable roots cover the temp area in every mode but rarely the home: one directory is meant to serve a session under each mode so one count does not split. The accepted costs are named in `docs/HOOKS.md`: a temporary directory cleared during a request resets the count, and the guarded agent can reset its own count because its hooks run with its permissions. When the directory cannot be used the guard cannot save the count, and says so at most once per session while its marker can be written — as `hookSpecificOutput.additionalContext`, never a block, through a prompt or a `PostToolUse` event, because the DSH bridge drops a PreToolUse context; a `pre` says nothing and writes no marker. A count the directory still lets the guard read refuses a push past the limit; a directory it cannot read — a symlink or another user's — is never read; when even the marker cannot be written, prompt events warn every time and tool events stay silent. The once lives in a marker file named by session hash, inside `$CONTOUR_PUSH_GUARD_STATE_DIR` when that variable is set and in the system temporary area otherwise; set that variable to a directory this user can write when the default does not suit the machine.
- `contour hook install --push-guard {dsh,claude-code}` installs the guard's wiring for one harness, opt-in and independent of the `commit-msg` hook. Claude Code: the three rows (`UserPromptSubmit`, `PreToolUse` and `PostToolUse` with the `bash|Bash` matcher) merge into that checkout's `.claude/settings.json`, keeping every key and hook already there, refusing to write when the file cannot be parsed, and adding nothing on a second run. The guard runs in the sessions of whichever checkout carries that file, and once it is committed, every clone and worktree holding the commit carries the rows too. DSH: a hook bundle of its own under `~/.config/contour/push-guard/` — `hooks.json`, a `package.json` pinning the bridge at `0.3.0-rc.1`, and a generated `cordis.patch.yml` — and the command prints the `dsh plugin --profile <name> add …` line to run rather than running it. The bundle is deliberately apart from the skill plugin: the bridge pins one DSH version and a mismatch must not take the skill down, so a reinstall writes the same pin and overwrites a hand-edited `package.json`, and a newer DSH needs a Contour release carrying a newer pin. The bundle is one per user, and the wired commands name no checkout, so one installation guards every checkout in the profile that carries a policy. Every wired command ends in `|| exit 0`, so an old or missing `contour` blocks nothing. The installer refuses a symlinked `.claude/` directory or settings file — a broken link included — and a read-only `settings.json`, before it reads or overwrites either, printing a `contour:` message and exiting 2; a permission bit is no defence against root, which writes through it. Every file error from either installer, an unwritable `.claude/` or `~/.config` included, becomes the same report instead of a traceback, and a bundle file that is a symlink, not a regular file, or not writable is refused before anything is written; the settings file and the bundle files are then written atomically through the same helper.
- `contour hook doctor` says whether the push guard can work where it runs — `contour` on PATH, with `hook push-guard --help` exiting 0 there and `--version` at least the running CLI's because every wired command ends in `|| exit 0` and an older CLI would silence the guard (a failed or timed-out run, an unparsable version and an answer that cannot be decoded are not ready), Python 3.11 or later, a usable state directory, `gh` present and logged in, a policy at the root, the remote reachable — and the age of the newest event any session's state has recorded for this repository: a fresh age shows only that some session's hooks stamped this checkout, not that the wiring of the session running the doctor is live, and a bundle that mounted but never fired can hide behind another session's stamp. It is meant to be run from inside a harness session, because the sandbox is what fails; exit 0 ready, 1 not ready, 2 could not run.
- This repository's wiring: `tools/gate/hooks.json` registers `tools/gate/push_guard.py` for `UserPromptSubmit`, `PreToolUse` and `PostToolUse` of the bash tool, bounded to this checkout the way the gate is; `tools/gate/gate.py` starts every block reason with the `[contour-gate]` constant so a gate block no longer resets the count; and `tools/blusher-hooks/stop.py`, which `scripts/setup_blusher_hooks.py` now points the generated `Stop` command at, prefixes Blusher's block reason the same way without changing Blusher. `docs/HOOKS.md` documents the guard and the known gaps.
- `tools/hook-liveness/dsh.zsh`, a `dsh` wrapper to source from `~/.zshrc` that warns when the hook bridge in any profile cannot match the runtime, because a hook that never loads looks the same as one with nothing to refuse. It waits for Enter only when stdin and stderr are both terminals, so a piped command keeps its input, and it is development tooling: the wheel does not carry it.
- The skill's `Co-authored-by:` rules: the full trailer, `Name <email>`, names the model that did the work rather than the harness running it, and a model whose address a non-empty `commits.agents` lacks stops and offers to add the address, wherever the policy permits or requires a trailer, instead of borrowing another model's signature. Under a required trailer the change is made by a session of an already listed model, and the owner lands it when none is available; a model that does not know its own address leaves the line out under `allow` and asks the user under `require`, never inventing one. This repository's `.contour/FORMATS.md` examples sign with the model's own name.

### Changed

- The skill's push counting, which every session follows with or without a hook wired, moved both ways. 1.5.0 counted the pushes made to answer a review. The release counts every push after the pull request is open that brings new commits of the branch's own, whether or not it answers a review, so some pushes that counted are now free and some that were free now count. Any next message from the user, a question included, resets the count, where 1.5.0 asked for a new request. The key's name and its default of `1` are unchanged; `docs/POLICY.md` describes the counting.

## [1.5.0] - 2026-12-27

### Added

- `prs.max_pushes_per_request` (default `1`): how many times an agent may push to answer reviews before it must come back to you. Every such push counts, an amend that only repairs a message included; the push that opens the pull request does not. A new review gives no new allowance, only a new request from you does, and at the limit the agent stops and reports what is still open. Use a CLI from this release or later wherever a policy names the key: 1.4.0 and older reject it and exit 2, so upgrade every local CLI and the commit-msg hook, not only CI's pin.
- The skill runs `contour check --current --new` before a push that answers a review, adding `--strict` when the repository's CI runs it, and pushes only when it succeeds; without the CLI it checks by hand and says so. A failure that shows up after a push means stop and ask.
- Under `merges.method = "squash"`, a landed commit is still judged by the `commits` rules, with two allowances: the trailing ` (#<n>)` is dropped before every subject rule, and a `### Why` heading counts as the `Why:` section, so a body built from `prs.body_sections` can pass `contour check --commit` or `contour check --current`, the two that judge a landing after a GitHub merge; `--new` sees it only while the landing is unpublished. Every other `commits` rule still applies: a free-form subject, a required scope, an empty section or a missing section is still reported, unless the whole body passes the 1.4.0 label-only reading, which is still accepted; dropping the suffix can make a subject that ended in `)` fail a `forbid` period rule.

### Changed

- The push limit defaults to `1` instead of `5`. This skips the deprecation step the README's Stability section describes for a change of meaning, by the owner's decision: one push per request is what the key name promised, and `5` let a review loop run unchecked.
- A deprecation may be reported as a note, which `--strict` does not fail on; README "Stability" now says deprecation notice rather than warning. Read the notes before a major upgrade.
- The pull-request example in `FORMATS.md`, shipped and generated, is two blocks, `Title` and `Body`, so copying the two blocks separately avoids repeating the title; `check --message --as pr` still reads one file, with the title on line 1.

### Deprecated

- `prs.single_attempted_address_max_steps` is renamed to `prs.max_pushes_per_request` and removed in v2.0.0. Rename it in place, with the CLI pin upgrade in the same pull request: `check` reports the old name as a note, and a note does not fail `--strict`. It still works until then; when both are set, the new key applies, the note says the old one is ignored, and the old key's own value is not validated. On its own, the note names the value in force while it is above the default of `1`, because a scaffold from 1.3.0 through 1.4.0 wrote the key at `5`; deleting the line, or setting the number to `1`, returns the limit to the default. Its value is now read as pushes rather than fixes, which is stricter when an amend is needed. `show --json` keeps printing the old key, equal to the limit in force; the plain `show` output lists the new name only. An upgrade needs no delete-then-upgrade step, and the new key is needed only when the limit should differ from `1`. On its own, the old key draws the rename note however its value is written, invalid included.

## [1.4.0] - 2026-12-25

### Added

- `contour check` prints one line to stderr at the start of every run whose arguments parse, naming the skill version it expects, so a repository whose plugin pin is behind the CLI stops being silent. It appears in CI logs, the commit-msg hook and `--json` runs alike, and changes no exit code, count or stdout byte.
- The skill carries `Contour skill version`, and an agent stops and asks the user to update it when the CLI names a newer number, or when `policy.toml` has a key the skill's `references/POLICY.md` does not list.
- `contour init --only-skill --force` refreshes the skill copies a repository already has and touches nothing else; without `--force` it exits 2.

## [1.3.1] - 2026-12-25

### Fixed

- `check --message --as merge` applies `subject_max` and `commits.language` to merge and squash landings, and a rebase policy's merge commits keep both checks; a squash's ` (#<n>)` does not count toward the limit, in `--as merge` or once the commit is on the default branch.

### Changed

- Under `agent_may_address_review = "always"`, a bot comment is trusted only with a REST `user.login` of `github-actions[bot]` and a `<!-- claude-review -->` body, and a person's write access is read from the collaborators endpoint; the rest are reported and awaited. This narrows what `always` acts on and ships in a patch release, without the deprecation step under Stability in the README, as security hardening.
- A new review does not reset `prs.single_attempted_address_max_steps`.

## [1.3.0] - 2026-12-24

### Added

- `prs.agent_may_address_review` (`never`/`on_request`/`always`; default `on_request`): whether an agent addresses review findings or reports them and stops.
- `prs.single_attempted_address_max_steps` (default `5`): the most fix-and-push steps in one attempt at addressing a review.

### Changed

- The generated policy and the shipped templates include both keys; use a v1.3.0 or later CLI with a scaffold from this release.

## [1.2.0] - 2026-12-23

### Added

- `contour init --stealth`: write only `.contour/policy.toml`, `.contour/FORMATS.md` and a `.contour/.gitignore` containing `*`, so a project you do not own never tracks Contour; the closing line says `NOT hidden` when the folder is already tracked or an existing `.gitignore` is partial.
- `prs.draft`: `require` opens a pull request as a draft, `forbid` opens it ready; the agent never marks a draft ready. Skill-only, because the checker cannot see host state.
- `merges.agent_coauthor`: the same trailer rule for a merge or squash landing message.
- A `/contour-init` Claude Code command and a skill fallback that copies `references/scaffold/` — the same policy, formats and pull-request template `init` writes — when the CLI is absent.
- `contour init --no-pr` (and `--side none`): forbid pull requests, commit straight to the trunk, skip the pull-request template and omit the inert `[prs]`, `[merges]` and `[sync]` sections.
- `contour init` writes a starting `.contour/FORMATS.md` from the policy; an existing file is kept. It carries commit, merge (or squash) and pull-request examples in the policy's language, plus branch names, and follows `add_period` and the scope rules.
- `add_period` accepts `。` as well as `.`, and the scaffold applies the paragraph rule to every language and to the squash landing body.
- `--json` reports a `notes` count.

### Changed

- `agent_coauthor = "allow"` with an empty `commits.agents` is a `note`, not a warning, so it never fails `--strict`.
- A fresh `init` is clean under `check` and `--strict`: the generated policy omits the neutral agent keys and the sections that cannot take effect.
- `init` names an existing `AGENTS.md` or `CLAUDE.md` it appends to, and lists every updated file.
- The README leads with governance: a subtitle, a lifecycle table, a pull-request example, the five public repositories using Contour, and a three-step quickstart.
- The DeepSeek Harness install is a no-clone `git+...#<tag>&path:/plugin` install; the plugin descriptions share the coverage sentence.
- CI re-checks the pull-request text when its body is edited.

### Fixed

- The stealth closing line no longer claims a folder is hidden when it is already tracked or its `.gitignore` does not cover it.
- The formats scaffold applies the paragraph period in every language and in the squash body.

## [1.1.0] - 2026-12-21

### Added

- `prs.align`: `check --current` reports a branch that does not contain the default branch's head; `init` mirrors the GitHub ruleset.
- `commits.agent_coauthor` and `commits.agents`, for the agent's own co-author trailer; `agents` holds emails and acts as a candidate set.
- `prs.agent_coauthor`, a separate switch for the pull-request body.
- `allow` on either trailer key is an allowlist when `commits.agents` is set; an empty list permits any co-author and warns.
- `branch.temporary`, to refuse a branch outside `long_lived` under a long-lived side.
- `sync.exempt`, to leave one deliberately lagging long-lived branch alone.
- `merges.coauthors`, for the authors a squash landing must credit; `--range A..B` supplies them.

### Changed

- A conflict is listed and left to the user; the skill says never to resolve one alone.
- Blusher is pinned to 1.0.0.

### Fixed

- `contour show` ends quietly when its reader closes the pipe instead of printing a traceback.

## [1.0.0] - 2026-12-18

### Added

- A stability contract in the README, and this file.
- `branch.remote`, so a fork or a renamed remote is not assumed to be `origin`.
- `branch.snapshots`, a list of read-only record branches that are never deleted.
- `contour hook install`, an opt-in commit-msg hook.
- `contour check --new`, for the commits the default branch lacks.

### Changed

- `check --sync` in reset mode compares the trees before advising a reset.

### Fixed

- A squash landing subject is judged by `prs.scope`, not `commits.scope`.

## [0.10.0] - 2026-12-17

### Added

- `prs.scope`, a tri-state for the pull-request title's `(scope)`.

### Changed

- This repository forbids scopes in its commits and pull-request titles.

## [0.9.0] - 2026-12-17

### Added

- `commits.scope`, a tri-state (`allow`, `require`, `forbid`) for the conventional `(scope)`.

## [0.8.0] - 2026-12-17

### Added

- `contour init --no-template`, `--no-agents` and `--only-policy`.

### Changed

- `merges.message_body_required` defaults to `[]`, so a GitHub button merge no longer fails.
- `--policy-ref` uses the working tree's policy for the one adoption pull request, then the defaults.

## [0.7.1] - 2026-12-17

### Fixed

- `check --current` in a repository with no commit reports `checked 0 commit(s)` instead of a traceback.

## [0.7.0] - 2026-12-17

### Added

- `commits.allow_pr_to_default`, separate from `commits.allow_direct_to_default`.
- `contour init --direct`, which allows commits on the trunk.

### Changed

- The README shows the four landing paths.

## [0.6.0] - 2026-12-16

### Added

- `prs.title = "conventional"`, independent of `commits.format`.

## [0.5.0] - 2026-12-16

### Added

- `--policy-ref REV` on `check` and `show`, and a `contour` CI job.

### Changed

- The skill names one merge command per method and place.

### Fixed

- A squash subject drops GitHub's ` (#<n>)` before `{title}` is judged.
- A remote-tracking sync merge no longer owes a body.

## [0.4.0] - 2026-12-16

### Added

- A Claude Code plugin beside the DeepSeek Harness bundle.

### Changed

- The canonical skill lives in `skills/contour/`.

## [0.3.0] - 2026-12-16

### Added

- `check --message FILE --as pr` judges a pull-request title and body before it opens.

## [0.2.0] - 2026-12-16

### Added

- `[add_period]`, a tri-state rule for the period at the end of a text.

## [0.1.0] - 2026-12-16

### Added

- The policy file, `contour check`, the `contour` skill and the runbook.
