# Hooks

Contour ships two kinds of hook:

- `contour hook install` is opt-in: it writes a `commit-msg` hook that
rejects a commit whose message breaks your policy, before the commit exists.

- `contour hook push-guard` is a **harness hook**: after the pull request is open, it counts every push that brings new commits of the branch's own, whether or not it answers a review. **Past `prs.max_pushes_per_request` it refuses a push before the command runs.**

This page is about the push-guard hook, which is the product's first harness gate: inside the harness it is the only refusal the product makes.

[Configure](./configure) and [Policy](./policy) state what counts as a push. The guard counts from git's remote-tracking reflog and never parses
shell; where its count differs from what the skill states, the difference is named under [Known
limitations](#known-limitations).

## What push guard does, and when it refuses

The guard answers three harness events:

| Event | What happens |
|---|---|
| `UserPromptSubmit` | The count resets to 0 and every cursor is retaken. Any next message, a question included, resets it. |
| `PreToolUse` | Pushes since the last look are counted, and a past-limit command that mentions `git` and then `push` is judged by a dry run and denied before it runs. |
| `PostToolUse` | The command's pushes are counted, so the limit holds for the next call. |

A refusal says that nothing in the command ran, a commit included. The answer about a command is a `deny` decision or silence — never `ask`.

The guard refuses only when all of these hold:

- A harness runs the hook in this session, and the wiring's reach differs by harness: the Claude
  Code rows live in one checkout's `.claude/settings.json` and guard the sessions of the checkouts
  that carry that file — commit it, and every clone and worktree holding the commit carries them
  too. The DSH bundle is added to a profile and then guards every checkout under that profile that
  carries `.contour/policy.toml`, not only the one `contour hook install` ran in. Where no harness
  runs the guard, the limit there is a skill rule the agent follows on its own, and `contour check`
  never enforced it before and still does not.
- The refusal needs a policy above the command: the guard acts only where the command's directory
  resolves, through the nearest ancestor, to a `.contour/policy.toml` — so a nested repository with
  no policy of its own runs under the policy of the checkout around it, and where no ancestor
  carries one nothing is ever denied.
- The session's count for this request has reached the limit. The count belongs to one message: any
  next message, a question included, resets it.
- The command names a push: any line that contains the word `git` and, later, the word `push`, as
  whole words, once line continuations are joined and quotes stripped. So `git commit -m "fix: push
  count."` and `git log --grep push` are refused too. A command with no match is let through unread.
- The judgment cannot clear it. A matching command is read at all only when the whole of it is one
  plain `git push` line with allow-listed options (`-u`, `--set-upstream`, `-f`, `--force`,
  `--force-with-lease`, `--force-if-includes`, `--tags`, `--follow-tags`, `--all`) and a configured
  remote; anything else — a `cd`, a second command, a pipe, a redirect, a comment, an option before
  `push`, a URL as the remote — is refused unread. The read runs `git push --dry-run` with the
  counting code and passes the command only when nothing the dry run reports would count. Past the
  limit even `git push --dry-run` is refused unread, because `--dry-run` is not one of the
  allow-listed options. A matching command the guard cannot finish judging in time is refused as
  well: a refusal that cannot be sure still refuses.

Under the limit, or with no match, the guard says nothing and the command runs. A plain push with
nothing to count passes when run alone, for example as `git push origin feat`. A plain push to a
branch with no open pull request passes only where `gh pr list` can answer: when the lookup fails
(no `gh`, no login, no network in the hook sandbox), the branch is treated as open and the push is
denied past the limit.

What the guard does not judge: which review findings the user named. `prs.agent_may_address_review`
decides what an agent does with a review, and no code enforces it. The guard only counts pushes and
refuses them.

## What you need, and how to install it

**The guard needs Contour 1.6.0 or later. Upgrade the CLI before you wire it.** Contour 1.5.0 has
neither `hook push-guard` nor the `--push-guard` option, and every wired command ends in
`|| exit 0`: with an older or missing CLI that fallback makes the guard exit 0 and say nothing, so it
blocks nothing but also guards nothing. Hand-wired commands without the fallback are worse on an old
CLI — its exit 2 turns into a block on every prompt and tool call.

**It also needs Python 3.11 or later where the CLI runs, and the `gh` CLI installed and logged in.**
The guard asks `gh pr list` whether a branch has an open pull request while it counts every settled
push, not only past the limit; where that answer cannot come — no `gh`, no login, a remote that is
not GitHub, no network in the hook sandbox — every branch is treated as open, so a count at the
limit refuses pushes you expected to pass. `contour hook doctor` checks all three.

`contour hook install --push-guard {dsh,claude-code}` wires the three events for one harness. It
never touches the `commit-msg` hook and never writes a policy: a checkout without
`.contour/policy.toml` keeps the guard silent, and `contour init` creates a policy.

### Claude Code

- The rows are merged into that checkout's `.claude/settings.json`: they guard the sessions of
checkouts carrying that file only, and another checkout needs its own install — but commit the
file, and every clone and worktree holding that commit carries the rows too.
- Every key and hook already there is kept, a file that cannot be parsed is refused with nothing written, and a second run adds nothing.
- A `.claude/` directory or settings file that is a symlink, a broken link included, or a
settings file that is not writable is refused before it is read or overwritten, and the install
exits 2 with a `contour:` message.
- Refusal is a permission-bit check, so a process running as root can still overwrite the file.

### DeepSeek Harness

The command writes a hook bundle under `~/.config/contour/push-guard/` — `hooks.json`, a
`package.json` whose bridge dependency is pinned at `0.3.0-rc.1`, and a generated `cordis.patch.yml`
— and prints the command to run:

```console
$ contour hook install --push-guard dsh
push guard bundle written: /home/user/.config/contour/push-guard
next: dsh plugin --profile <name> add /home/user/.config/contour/push-guard
the bundle lives outside any checkout (under ~/.config/contour/); install it on every machine that runs sessions
the bridge is pinned at 0.3.0-rc.1; a reinstall writes the same pin, so a newer DSH needs a Contour release carrying a newer pin, or a manual edit of /home/user/.config/contour/push-guard/package.json
a reinstall overwrites a hand-edited package.json
check it from inside a harness: contour hook doctor (exit 0 ready, 1 not ready)
```

- The bundle lives outside any checkout, one per user, so it is written once per machine; the
`dsh plugin --profile <name> add` command wires it into each profile that should run the guard.
- The wired commands name no checkout, so one installation guards every checkout in a profile that carries
a policy.
- The bridge pin is exact on purpose: a bridge that does not match the running DSH mounts
nothing and says nothing, so a newer DSH needs a Contour release carrying a newer pin, or the manual
edit the message names; reinstalling this Contour writes the same pin and overwrites a hand-edited `package.json`.
- A `hooks.json`, `package.json` or `cordis.patch.yml` that is a symlink, not a regular file, or not writable is refused before anything is written; the `~/.config/contour` directory itself
may be a symlink.

## Checking it: `contour hook doctor`

`contour hook doctor` says whether the guard can work where it is run, and it is meant to be run
from inside a harness session, because the sandbox is what fails:

```console
$ contour hook doctor
ok    contour on PATH
ok    contour hook push-guard --help runs
ok    contour 1.6.0 or later on PATH
ok    python 3.11 or later
ok    state directory /tmp/contour-push-guard-501
ok    gh on PATH
ok    gh logged in
ok    policy found at /repo/.contour/policy.toml
ok    remote reachable
latest event: 2 second(s) ago
```

Exit 0 means everything the guard needs is here; 1 names what is missing; 2 means the doctor could
not run. It runs the `contour` it finds on PATH: `hook push-guard --help` must exit 0 and
`--version` must be at least the running CLI's version, because every wired command ends in
`|| exit 0` and an older CLI would silence the guard. A failed, timed-out or unparsable answer is a
failure, and an answer that cannot be decoded is one too, so the doctor exits 1 instead of calling
an old CLI ready or crashing with 2.

What the doctor cannot judge:

- The last line, the age of the newest event any session's state has recorded for this repository,
  is not this session's heartbeat: a fresh age shows only that some session's hooks stamped it, not
  that the session the doctor runs in is wired.
- "No hook event has arrived" does not prove a dead mount either: a shell inside a file sandbox can
  have a different `TMPDIR` from the hooks, so it reads a state directory the hooks never write.
  When there is no event, the report names the directory it looked in; compare that answer with the
  hooks' own directory before concluding the wiring is dead.
- The policy line looks only for `.contour/policy.toml` at the checkout root, and the remote line
  probes the alphabetically first configured remote, not the policy's `branch.remote`. A fully
  nested repository guarded by an outer checkout's policy is reported as unguarded even though the
  guard works there. Both limits are named under Known limitations.
- Everything green says the guard can work here. It never says a command was refused, and it does
  not test the count.

## When a push is refused

The refusal reaches the agent as a `deny` decision with a reason, and the reason is the instruction
to follow:

- Nothing in the refused command ran, a commit included. If the same command also had to commit,
  run `git commit` on its own — and that lone command, its message included, must not put the word
  `push` after `git`: `git commit -m "fix: push count."` matches the words and is refused past the
  limit even run alone. Reword the message and the commit runs; the match is on the words, not the
  intent.
- A push with nothing to count passes when run alone as `git push <remote> <branch>`. A push to a
  branch with no open pull request passes only where `gh pr list` can answer: when the lookup fails,
  the branch is treated as open and the push is denied past the limit.
- Do not push another way around a refusal. Report what is left, open review findings included, and
  stop.
- A new message from the user allows another push: the prompt event resets the count.

When the guard's own notice says the state directory cannot be used, the reset has nowhere to be
saved and the refusal can stand through new messages until the directory is fixed — set
`$CONTOUR_PUSH_GUARD_STATE_DIR` to a directory this user can write and start a new request. The
limits this notice sits in are under Known limitations.

## Known limitations

The hook catches forgetting, not an agent that works around it. Accepted limits:

- **What the counter cannot see.** It skips merge commits, so an edit or a conflict resolution made
  inside one is invisible; the skill still counts that push and forbids a review fix there. A
  conflict resolved during a rebase counts only when it changes a commit's own diff or message, and
  an amend that moves a line during a rebase onto a new base is not counted.
- **What the refusal cannot see.** A push hidden in a script, a variable or an alias is counted but
  not denied beforehand; a push to a URL or through `gh api` is not seen; the agent can edit the
  hook. A push into another checkout from inside a command (`cd ../other && git push`,
  `git -C ../other push`) is not counted while the guard has no cursor for that checkout, and is
  never refused through such a command; one count does not cover every checkout a request touches.
- **One command can push past the limit.** Nothing is denied under the limit, so a single command
  that pushes twice runs both pushes and can land one past a limit of one. Both count, and the next
  matching command is denied.
- **Refusals of normal pushes.** A clean rebase over an upstream rename of a file the branch
  changed counts as a push, and so does a clean rebase of more than 50 commits: the guard counts
  such a range 1 without comparing, so it settles inside the deadline where the skill's rule would
  count it 0. Both are refused past the limit. Bring the base in with a merge instead
  (`sync.strategy = "merge"`), which counts 0.
- **Passes of pushes that change work.** A force push that only drops the tip commit passes, because
  nothing new arrives. A push from another terminal or session during a request is counted too.
- **Time and identity.** When `gh pr list` fails (no `gh`, no login, a remote that is not GitHub),
  the opening push counts too. Pull requests are matched by head branch name alone, so a fork's
  pull request from a branch of the same name makes pushes to yours count. Because the pull
  request's time is GitHub's and the push's is this machine's, a push within a few seconds of the
  opening can be judged wrong.
- **Reflog edges.** A ref the cursor does not hold is judged by its newest reflog entry only: two
  pushes to it in one command count 1, and a push followed by a fetch in one command counts 0. A
  ref pushed away from its cursor tip and force pushed back inside one command is undercounted. A
  sync merge or rebase from a base on another remote (`upstream/main` in a fork, with `origin/main`
  stale) counts as a push. Under `core.logAllRefUpdates=false` nothing is counted, so nothing is
  ever refused.
- **Other Stop hooks reset the count.** A Stop block fires `UserPromptSubmit` with its reason as the
  prompt, and only a reason starting with `[contour-gate]` — the constant the package exposes for a
  gate's own block reason — is left alone. Any other Stop hook that blocks resets the count, which
  gives one more push to the same request.
- **No lock on the state file.** Two sessions sharing one state file can lose a count.
- **The guarded agent can reset its own count.** The agent's hooks run with its permissions, so it
  can write the state directory, including deleting a state file or setting
  `$CONTOUR_PUSH_GUARD_STATE_DIR` to a fresh directory. The guard catches forgetting, not an agent
  that chooses to defeat it.
- **A cleared temporary directory resets the count.** The state lives under the system temporary
  area so every sandbox mode can write it; the accepted cost is that the temporary area being
  cleared during a request starts the count over.
- **The doctor tests the wrong remote.** The remote line probes the alphabetically first configured
  remote, not the policy's `branch.remote`: a checkout with `backup` and `origin` configured is
  tested through `backup`. A dead `backup` fails a doctor whose guard is fine, and a dead `origin`
  passes one whose pushes can never reach the policy's `branch.remote`.
- **The doctor and the install note miss an outer policy.** Both look only for
  `.contour/policy.toml` at the checkout root they resolve, while the guard takes the nearest
  ancestor that carries one. In a nested repository guarded by an outer checkout's policy the doctor
  exits 1 and both suggest `contour init`, which would add a nested policy that overrides the outer
  one — even while the guard counts and refuses.
- **The count can split across sandboxes.** One session's events share a count only while every
  hook process sees the same temporary area; the state directory is read from each process's own
  environment. A sandboxed shell can already see a different `TMPDIR` from the hooks — that is why
  "no hook event has arrived" can show under live wiring. The live trials counted and refused, but
  their scope is narrow: DSH was tried in `workspace-write` only, never in a read-only sandbox, and
  the other trial ran in Claude Code. If hook processes differ between modes, one request's count
  splits into counts that each refuse on their own.
- **A new message cannot reset an unwritable state directory.** When the directory holds a readable
  count but refuses writes, the prompt event has nowhere to save the reset: the stored count at the
  limit keeps refusing that session's matching pushes, new messages included, until the directory
  is writable again — and the refusal text still promises that a new message from the user allows
  another push. The once-per-session notice is the sentence to act on: fix the directory, or set
  `$CONTOUR_PUSH_GUARD_STATE_DIR` to one this user can write, and start a new request.

## How it works

### The state directory

The state lives outside the repository, one file per session, in a per-user directory under the
system temporary area — `contour-push-guard-<uid>` on macOS and Linux, or `$CONTOUR_PUSH_GUARD_STATE_DIR`
when that variable is set. The hooks of one session can run under different file-sandbox modes, and
the temporary area is writable in each of them, so one directory is meant to serve them all and one
count not to split; what that assumption costs is named under Known limitations. On a shared machine
the name carries your user id, and a directory there that the current user does not own is refused
rather than written through. A temporary directory cleared during a request resets the count; the
guard starts over on the next event.

When the state directory cannot be used, the guard cannot save the session's count and says so at
most once per session while its marker can be written — as `hookSpecificOutput.additionalContext`,
never as a block — through a prompt or a `PostToolUse` event only. A `pre` event says nothing,
because the DSH bridge drops a PreToolUse context and the warning would be lost. A count the
directory still lets the guard read refuses a push past the limit; a directory it cannot read — a
symlink or another user's — is never read. When even the marker cannot be written, prompt events
warn every time and tool events stay silent. The marker lives inside the directory named by
`$CONTOUR_PUSH_GUARD_STATE_DIR` when that variable is set, and in the system temporary area
otherwise. Set `$CONTOUR_PUSH_GUARD_STATE_DIR` to a directory this user can write when the default
does not suit the machine.

The guard never fails the harness: every entry point exits 0 and prints at most one JSON object, so
the exit code is never the signal.

### Wiring it by hand

The command reads the harness payload on stdin and answers one JSON object on stdout:

```console
$ echo '{"session_id":"s","cwd":"/repo","tool_input":{"command":"git push"}}' \
    | contour hook push-guard --event pre
```

Register it for the three events in your harness's hook config. Claude Code reads
`.claude/settings.json`; DSH reads a `hooks.json` through the same bridge. `contour hook install
--push-guard` writes this shape for either harness, with `|| exit 0` on every command; the shape:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "contour hook push-guard --event prompt || exit 0", "timeout": 30 }] }
    ],
    "PreToolUse": [
      {
        "matcher": "bash|Bash",
        "hooks": [{ "type": "command", "command": "contour hook push-guard --event pre || exit 0", "timeout": 30 }]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "bash|Bash",
        "hooks": [{ "type": "command", "command": "contour hook push-guard --event post || exit 0", "timeout": 30 }]
      }
    ]
  }
}
```

Wiring the command by hand — into a config no installer touches — is fine, but the guard stays
silent in every checkout such a config does not reach; `contour hook doctor` is how a session tells
whether the wiring it runs under is live.
