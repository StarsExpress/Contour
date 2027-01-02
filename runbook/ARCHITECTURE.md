# Architecture

> **Load when:** you are about to change `src/contour/`, `scripts/check.py` or `tools/gate/`, and you
> want to know how the parts fit before you edit one of them.

Contour records how a repository wants version control done. A policy file states the parameters, the
product applies them to branch names, commit messages, history and pull requests, and a skill tells an
agent how to follow the same parameters while it works. The product is a library and a CLI; it has no
daemon, no network call and no dependency outside the standard library.

## Boundaries

Three artifacts ship or run, and they have different jobs. Keeping them apart is what lets the product
stay independent of this repository's own house rules.

```mermaid
flowchart LR
    subgraph shipped["Shipped in the wheel (src/contour)"]
        product["policy model, checks,<br/>scaffold, work, archive, CLI"]
        packageSkill["data/skill/ — generated copy"]
    end
    subgraph dev["Development only — never shipped"]
        scripts["scripts/ — check, sync_skill, setup_*"]
        tools["tools/ — gate, blusher-hooks, hook-liveness"]
        runbook["runbook/ — this documentation"]
        tests["tests/ — unittest suite"]
    end
    canonical["skills/contour/ — the only editable skill text"] -->|"sync_skill.py"| packageSkill
    canonical -->|"included at build"| site["docs/ — the user site, never in the wheel"]
    canonical -->|"sync_skill.py"| bundleSkill["plugin/assets/skill/ — generated copy"]
    canonical -->|"sync_skill.py"| repoSkill[".agents/skills/contour/ — generated copy"]
    scripts -->|"builds and inspects"| shipped
    tests -->|"imports"| product
    tools -->|"runs scripts/check.py"| scripts
```

- **`src/contour/` is the product.** `pyproject.toml` packages it, and the wheel check asserts that the
  skill files travel inside it.
- **`scripts/`, `tools/`, `runbook/` and `tests/` are development tooling.** They may import the
  product; the product never imports them, and the wheel check rejects `tools/`, `runbook/` and `docs/`
  by name.
- **`skills/contour/` is canonical, and doubles as the Claude Code plugin's skill directory.** The
  package, DSH bundle and `.agents` copies are generated; editing one is how a copy drifts.

## The Policy Pipeline

Every command that judges something starts the same way: find the repository root, read
`.contour/policy.toml` from it, merge the file over the built-in defaults, validate the result, then
apply it. A policy with an error ends the run with exit 2 before anything else is judged; a file that
is not valid TOML is one line on stderr, not a traceback. `--policy-ref REV` reads the policy from
that revision instead of the working tree, which is how a CI job keeps a pull request from relaxing
the rule it is judged by.

```mermaid
flowchart TD
    start(["contour check / show / work / archive"]) --> find["policy.find_repo_root<br/>nearest ancestor with .git"]
    find --> read["policy.read_raw<br/>TOML or a clear error"]
    read --> merge["policy.deep_merge over DEFAULTS"]
    merge --> validate["policy.validate<br/>unknown keys, types, contradictions"]
    validate -->|"errors"| exitTwo["exit 2: cannot run"]
    validate -->|"clean or warnings"| apply["checks: branch, commit, history"]
    apply --> report["Violation list: error, warning or note"]
    report --> exit["exit 0 clean, 1 violations"]
```

- **No file means defaults**, not a failure: `contour show` and `contour check` both work in a
  repository that never adopted a policy. The skill says the same and mentions it once.
- **Warnings are not errors.** `--strict` promotes them, and that is the documented tightening step.
- **Exit codes are the contract**: 0 clean, 1 violations, 2 cannot run, 3 a write that needs
  `--confirm`. A 2 or a 3 is never reported as clean.
- **A renamed key keeps working until a major.** `prs.single_attempted_address_max_steps` is still
  read and still printed by `show --json`, equal to the limit `prs.max_pushes_per_request` sets, and
  `validate` reports it as a note that the old name is gone in v2.0.0, so `--strict` does not fail
  on it; on its own, the note names the value in force while it is above the default of `1`. Beside a
  declared new key the old value is not validated at all, because the key is ignored. The rename is
  the shape a deprecated key follows: read it, report a note, print it, and remove it in the next
  major.
- **`check` names the skill version it expects, on stderr.** One line at the start of every run, in
  every mode, `--json` and the commit-msg hook included. It is a notice, not a finding: the exit code,
  the `--strict` result, the counts and every stdout byte are what they were. The skill carries
  `Contour skill version` under its title, and an agent that sees a newer number stops and asks for
  the skill to be updated, because an installed skill cannot learn a new rule but it does run the
  check.

`checks.py` is where the policy meets Git: a branch name against `branch.naming` and its types, a
commit message against `commits.format`, language and body sections, and a range of history against
the same rules. A commit is a merge when git reports more than one parent for it; only a message with
no commit yet is guessed from the text, which is git's `Merge ` wording or the policy's own template.
A git-generated sync merge (`Merge branch '<default>' into ...`) skips the subject template but still
owes `merges.message_body_required`. `contour check --commit A..B` judges every commit the range
names, oldest first, and prints its short hash with each finding; nothing outside the range is read,
so a repository that adopts Contour mid-life is never asked to rewrite history. The run says how
many commits it checked, and a shallow clone whose base is missing exits 2 with the
`fetch-depth: 0` hint. `contour check --message FILE --as commit|merge|pr` judges a message that has no
commit yet; `pr` reads the title from the first line and the body from the rest, and requires text under
each policy section; a merge subject defaults per method (`merge` the branch template, `squash` `{title}`,
`rebase` none), and a squash body is the pull-request body. With `sync.after_merge = "fast-forward"`, `contour check --sync` also compares every
long-lived branch against the default branch (remote-tracking refs when they exist) and reports a
branch that lags behind or has diverged. `commit_message` resolves a revision through `git log -1 --format=%B`; the module
never rewrites history. Under `squash`, a commit the local or remote-tracking
default branch already contains has landed, and it keeps the `commits` rules with two allowances: its
trailing ` (#<n>)` is dropped before every subject rule, and each required section is read as a `###`
heading or a `Label:`, with `COMMIT_SECTIONS` as the vocabulary. A direct commit on the default branch
gets the same two allowances, because a landed commit is not told apart from one. Every other `commits`
rule still applies, so a landing written under different `prs` settings can still be reported.

## The Two Places an Agent Can Work

`work.mode` selects the surface, and both modes read the same policy:

- **`in-repo`** — the agent edits tracked files. Git sees every write.
- **`detached`** — `contour work start` unpacks the base commit into `work.dir` with no `.git`;
  `apply --confirm` copies it back, skipping any file the human changed since the base commit. The
  compare is by blob against the recorded base commit, never the current `HEAD`, so a commit made after
  `start` is not mistaken for an agent edit. Tracked dotfiles are editable and a symlink is left alone.
  `start` keeps the directory out of `git status` through `.git/info/exclude` and records its state in
  the git directory.

`archive` is separate: a plain copy of the default branch, cleared and rewritten on `sync`. Both
commands wipe only a directory that is empty or carries Contour's `.contour-managed` marker, and both
refuse a filesystem root, the home directory, the repository, anything inside `.git`, or anything that
contains the repository.

## The Skill Copies

`skills/contour/` holds `SKILL.md` and `references/`. `scripts/sync_skill.py` mirrors it into
`src/contour/data/skill/`, `plugin/assets/skill/` and `.agents/skills/`, and `--check` fails
when a copy differs. The cover page's frontmatter description is the one the bundle registers, and
`scripts/check_plugin.mjs` asserts that the bundled body and that description match the canonical
file. Four copies exist because a package install, a DSH bundle and the repository's own skill
discovery each need a real file, and the canonical directory is what a Claude Code plugin reads.

The worked examples have a repository-level override: `.contour/FORMATS.md`, when it exists, is read
instead of `references/FORMATS.md`; a repository that predates the rename keeps `.contour/formats.md`,
which the skill still reads and `contour check` warns about. It is the only skill-adjacent file that is not a generated copy —
it states *this* repository's shapes, while the shipped reference stays generic.

A repository that carries its own copies refreshes them with `contour init --only-skill --force`, which
rewrites whichever of `.agents/skills/contour/` and `.claude/skills/contour/` exist and touches nothing
else. This applies with a plugin installed too, because a repository copy can take precedence over the
bundled skill; a plugin-only or stealth checkout has no copy and only moves its pin.

## The Documentation Site

`docs/` is a VitePress site for people who use Contour, published to this repository's GitHub Pages
under `/Contour/`. `README.md` keeps one install, a short quick start and links into it.

- **Source names and addresses differ.** Page files are upper-case with underscores, and `rewrites` in
  `docs/.vitepress/config.mjs` publishes them lower-case with hyphens. Links between pages are written
  as addresses.
- **One reference.** `docs/POLICY.md` includes `skills/contour/references/POLICY.md` at build
  time, from line 5, which skips that file's title and introduction. Changing those opening lines means
  checking the range.
- **One changelog.** `docs/CHANGELOG.md` includes the root `CHANGELOG.md` at build time; edit only
  the root file.
- **The home page is a `layout: page`.** That keeps the sidebar without the article column of
  `layout: doc`, which squeezed the hero and underlined its buttons; `layout: home` shows no sidebar
  at all. The hero and the feature cards are theme components (`HomeHero`, `VPHomeFeatures` in
  `docs/.vitepress/theme/`), the notes under them sit in a `.vp-doc home-body` wrapper, and "Start
  Here" lists six links with the rest left to the sidebar.
- **The home page hero is custom.** `docs/.vitepress/theme/` puts the three install logos under the
  product logo. Its links name the `##` headings of `docs/INSTALL.md` and keep the `.html` suffix, so
  renaming a heading means changing the theme; nothing checks this. The logos are local files in
  `docs/public/platforms/`, and the favicon is a 64 px copy in `docs/public/favicon.png`, linked from
  `head` with the base spelled out. `themeConfig` carries no `editLink`, so no page offers an edit link.
- **Deploy.** `.github/workflows/docs.yml` builds on every pull request, because `build` is a required
  check. It deploys on a `v*` tag, or by hand from `main` or such a tag; a dispatch from any other
  branch only builds. It checks out the full history, which each page's last-updated time needs.
- **The gate does not build the site.** The Docs workflow builds it on every pull request; a local
  change shows up in `npm run build` or in that check.

## The Check Pipeline

`scripts/check.py` is this repository's definition of done. It runs the same steps in the same order
locally and in CI, and it fails closed: a step that cannot run is a failure, not a skip.

```mermaid
flowchart LR
    gate(["scripts/check.py"]) --> fast{"--fast?"}
    fast -->|"yes"| subset["skill copies<br/>unit tests<br/>style"]
    fast -->|"no"| full["skill copies<br/>unit tests<br/>style<br/>bundle smoke test<br/>wheel build"]
    subset --> verdict["exit 0 only when every step passed"]
    full --> verdict
```

| Step | Runs | Fails when |
|---|---|---|
| skill copies | `sync_skill.py --check` | a generated copy differs from `skills/contour/` |
| unit tests | `unittest discover -s tests` | any test fails |
| style | `blusher check .` | a finding, or Blusher cannot be imported |
| bundle | `node scripts/check_plugin.mjs` | the bundle's skill body or description drifts (skipped without Node) |
| wheel | `pip wheel` over a temporary copy of `pyproject.toml`, `src/` and the readme, then zip inspection | the skill is missing, or `tools/`, `runbook/` or `docs/` travelled |

`--fast` is a strict subset: the first three steps, which is what a hook can afford mid-turn. It is
never a different list, and `tests/test_gate.py` asserts the subset relation.

## The Gate

`tools/gate/` turns the pipeline into two hooks. It is not the product: no product command blocks an
agent, and `contour check` is for CI and for humans. The gate exists so this repository's own code is
checked while it is being written.

```mermaid
stateDiagram-v2
    [*] --> Clean
    Clean --> Blocked: gate fails, new signature
    Blocked --> Blocked: gate fails, another signature
    Blocked --> Warned: gate fails, same signature
    Warned --> Warned: gate fails, same signature
    Blocked --> Capped: five blocks since a clean stop
    Capped --> Warned: gate fails, any signature
    Clean --> [*]
    Blocked --> Clean: gate passes
    Warned --> Clean: gate passes
    Capped --> Clean: gate passes
```

- **`PostToolUse` (`write|edit`)** runs `gate.py --mark`, which runs `scripts/check.py --fast` and
  posts a failure as `hookSpecificOutput.additionalContext`. It never blocks: the agent can still
  finish the edit that fixes it. This is the feedback loop.
- **`Stop`** runs `gate.py`, which runs the full pipeline. A new failure blocks the stop with the tail
  of the output; the same failure only warns; five blocks without a clean stop is the cap, so a file
  the agent cannot fix costs one warning instead of a trapped session. A clean stop deletes the state.
  The warning is a `systemMessage`: Claude Code shows it, and DeepSeek Harness's bridge logs and
  ignores it, so that host simply allows the Stop.
- **The signature** is a hash of the failure lines -- step names, test ids, rule ids -- with line and
  column numbers dropped, so moving a finding is not a new failure but fixing one and uncovering
  another is.
- **The state** lives in the system temp directory, keyed by repository and session. It never enters
  the repository, so `git status` stays clean.
- **The hook is bounded per repository.** The bundle is installed for a profile, so it also loads in
  other repositories; `gate.py` acts only when the session directory sits inside a checkout with both
  `.contour/policy.toml` and `scripts/check.py`, and it prints nothing anywhere else.

The hook command comes from `hooks.json`, addressed through `${CLAUDE_PROJECT_DIR}`, so the tracked
file carries no absolute path. The profile row that mounts the bridge does carry them, which is why
`scripts/setup_gate.py` generates it and `.gitignore` keeps it out of the tree.

The bridge pins its DSH peers to one exact version, so a profile that holds the bridge from one
release mounts nothing on another: every row goes inactive and says nothing, and a gate that did
not load looks exactly like a gate with nothing to block. `tools/hook-liveness/dsh.zsh` closes
that gap for this machine: sourced from `~/.zshrc`, it compares `dsh --version` with the bridge in
every profile under `~/.dsh/profiles` that carries one before running anything, warns on a
mismatch, and never refuses the command. It waits for Enter only when both stdin and stderr are
terminals, so a piped or redirected run prints the warning and carries on. It is development
tooling for this machine's profiles rather than a product feature, and
`tests/test_hook_liveness.py` pins the warning, the pass-through and the wait that must not eat
a piped command's input.

## The Review Push Guard

`contour hook push-guard` is the decision a harness hook calls on every message and around every
tool call. It counts the pushes, and past `prs.max_pushes_per_request` it refuses a push before the
command runs — the product's first harness gate. The wiring's reach differs by harness: the Claude
Code rows guard one checkout, while a DSH bundle guards every checkout with a policy under the
profile it is added to. A session no harness wires keeps the limit as a skill rule. It exists because the rule was one the skill
could state and an agent could still overrun, as PR #74 did on 2026-12-29.

- **The count is a cursor.** The state, per session and outside the repository, holds one count and
  one cursor per git common dir: the tip of every ref under `refs/remotes/`, all remotes. Both tool
  events settle first — read one `git for-each-ref`, judge the refs whose tip changed, store the new
  tips — so a push counts once even when `PostToolUse` never runs, and a nested repository keeps its
  own cursor. The state directory is a per-user directory under the system temporary area, named by
  user id and refused when the current user does not own it, because hook commands run under file
  sandboxes whose writable roots cover the temp area in every mode but rarely the home, and one
  directory serves a session under each mode; `$CONTOUR_PUSH_GUARD_STATE_DIR` overrides it, and a
  temporary directory cleared during a request resets the count.
- **Only the reflog decides.** Only an entry whose subject is `update by push` can count, never a
  `fetch`; the old tip comes from the cursor, not from the reflog alone, because a clone writes no
  reflog for remote-tracking refs and entries expire. Each entry adds 1 or 0 however many commits it
  carries, so two pushes in one command count twice. A ref the cursor never held is compared with
  every tip the cursor does hold, so mirroring an already pushed branch to a second remote counts 0.
- **What counts** is a pair (fingerprint, full message) the old tip did not have, on a branch that
  had an open pull request created before the push. The fingerprint hashes the raw bytes of
  `git diff-tree` with every `@@` line cut and non-binary `index` lines dropped; the message comes
  from `git cat-file`, never decoded, so `log.showSignature` cannot make a signed commit differ from
  its unsigned replay. A reword, an amend, a CRLF-only or binary amend count 1; a clean rebase and a
  sync merge count 0, which `git patch-id` could not tell apart. A clean rebase over a rename in the
  base is the exception: the replayed commit names the new path, so its pair is new and the push
  counts 1, while the same base synced with a merge counts 0. Cutting the hunk headers lets an amend
  that only moves a line keep the pair, so it also counts when the merge base against the pull
  request's base is unchanged and the tree differs; a tip that shares no ancestor with the base is
  judged by its pairs alone. Merge commits are skipped, so the counter does not see an edit made
  inside one, although the skill counts it and forbids a review fix there. A side of more than 50
  commits counts 1 without comparing, so a large range settles inside the deadline.
- **Open means created before the push.** Settling asks `gh pr list --head <branch>`, once per pushed
  branch, for `headRefName`, `baseRefName` and `createdAt`, and reads each push's time from its own
  reflog entry, so a command that pushes and opens the pull request in one go counts 0. A lookup that
  fails counts the branch as open, and no further lookup is made in that settle.
- **The prompt resets.** Every message sets the count to 0, drops every cursor and takes a fresh one
  for `cwd` where a policy exists. A Stop gate block steers a new turn and fires the same event, so
  a prompt that starts with `[contour-gate]` changes nothing; the constant lives in the package.
- **The refusal reads a plain push, not the shell.** Only past the limit and only for a command whose
  line carries the word `git` and then the word `push` does the guard look at all, and it looks with
  `git push --dry-run --porcelain --no-verify`, judging each branch line with the same settle code —
  there is no second copy of the count. A command runs only when it is one plain `git push` with
  allow-listed options and a configured remote; a `cd`, a pipe, a URL, an option before `push` or a
  commit in the same command is refused unread. A `[new branch]` line is judged as settling judges a
  ref the cursor never held, so mirroring passes; a `[deleted]` or a tag line is free; a dry run that
  fails, a tip that cannot be resolved, or a deadline that runs out all deny. Once the count has
  reached the limit and the command matches, every later failure denies: the early returns and the
  exceptions that part 1 swallowed now refuse, because a refusal that cannot be sure still refuses.
- **It never fails.** The entry point exits 0 with no traceback whatever it is handed, one deadline
  shorter than the hook's timeout covers every `git` and `gh` call, and a call that fails or times
  out leaves its cursor as it was. `gh pr list` keeps its own 8-second limit inside that deadline, so
  a hung lookup counts the branch as open and leaves time for the `git` calls that follow.
- **An unusable state cannot save a count.** When the state directory cannot be used — not
  writable, a symlink, owned by another user — the guard cannot save the session's count, and says
  so at most once per session while its marker can be written, as
  `hookSpecificOutput.additionalContext` and never a block, through a prompt or a post event; a pre
  is silent, because on DSH the bridge drops a PreToolUse context and the warning would be lost
  while its marker recorded it as seen. A count the directory still lets the guard read refuses a
  push past the limit; a symlink or another user's directory is never read. The marker is named by
  session hash and lives inside the `$CONTOUR_PUSH_GUARD_STATE_DIR` directory when set, and in the
  system temporary area otherwise; when even the marker cannot be written, prompt events warn every
  time and tool events stay silent.
- **The doctor asks what the hook asks.** `contour hook doctor` runs from inside a session, checks
  `contour` on PATH — `hook push-guard --help` must run and `--version` must not be older than
  `__version__`, because `|| exit 0` silences an old CLI — the interpreter, the state directory,
  `gh`, a policy at the root and the remote, and prints the age of the newest event any session's
  state has stamped for this repository's git common dir. A fresh age shows only that some
  session's hooks stamped this repository, not that the doctor's own session is wired; "no hook
  event" does not prove a dead mount, because a shell inside a sandbox can use a different `TMPDIR`
  from the hooks. With no event, the report names the directory it looked in.

`src/contour/push_guard.py` holds the decision. This repository wires it in `tools/gate/`:
`tools/gate/push_guard.py` bounds the guard to this checkout (same git common dir) as the gate does,
passes every prompt through whatever its `cwd`, and prints the package's refusal; the package's own
state default already lives where the sandbox can write, so the wrapper points it nowhere and the
count it keeps is the count a `contour hook install --push-guard dsh` bundle keeps in the same
session; the wrapper passes rather than denies when either common dir cannot be read or the two
differ, so a push to this repository's remote started from outside the checkout — a
`git -C <this checkout> push` run from elsewhere included — is not denied here; `tools/gate/gate.py`
prefixes every block reason with the same `[contour-gate]` constant, and
`tools/blusher-hooks/stop.py` wraps Blusher's Stop hook to prefix its block reason too, so neither a
gate block nor a style block resets the count. A repository wired by another harness calls
`contour hook push-guard` directly and acts on any checkout that carries a policy. `contour hook
install --push-guard {dsh,claude-code}` is the product's own installer for that wiring — a
`.claude/settings.json` merge for Claude Code, a `~/.config/contour/push-guard/` bundle (bridge pinned
at `0.3.0-rc.1`, generated patch) plus a printed `dsh plugin … add` command for
DSH, deliberately apart from the skill bundle in `plugin/` so a bridge mismatch cannot take the
skill down; a symlinked or unwritable settings path is refused with exit 2 and nothing written, the
bundle files are written atomically, and every command it writes ends in `|| exit 0`, so an old or
missing `contour` blocks nothing.

## What Is Deliberately Not Here

- **No network, no daemon, no database.** The product imports the standard library and `git`. The one
  exception is the review push guard, which runs `gh pr list` to learn the open pull requests; a
  missing `gh` or a failed call counts the branch as open rather than stopping the guard.
- **No second style engine.** Blusher owns appearance; the product does not check Python style.
- **No general gate in `src/contour/`.** The product states rules where an agent reaches for them and
  leaves enforcement to CI and to humans; the one harness gate it ships is the review push guard in
  `src/contour/push_guard.py`, beside the opt-in `commit-msg` hook, which rejects a non-compliant
  message at the Git level. The runbook's gate is about this repository's code, not about anybody's
  Git habits.
