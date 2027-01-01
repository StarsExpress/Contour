# Hooks

Contour ships two kinds of hook. `contour hook install` is opt-in: it writes a `commit-msg` hook that
rejects a commit whose message breaks your policy, before the commit exists. `contour hook push-guard`
is a harness hook: it counts the pushes one user request spends answering reviews, and past the limit
it refuses a push before the command runs. This page is about the second one, which is the product's
first harness gate: inside the harness it is the only refusal the product makes.

The limit itself is `prs.max_pushes_per_request`; [Configure](./configure) and
[Policy](./policy) state what counts as a push. The guard counts the same thing the skill states,
from git's remote-tracking reflog, and it never parses shell.

## What it does

| Event | What happens |
|---|---|
| `UserPromptSubmit` | The count resets to 0 and every cursor is retaken. Any next message, a question included, resets it. |
| `PreToolUse` | Pushes since the last look are counted, and a past-limit command that mentions `git` and then `push` is judged by a dry run and denied before it runs. |
| `PostToolUse` | The command's pushes are counted, so the limit holds for the next call. |

A refusal says that nothing in the command ran, a commit included, and that a plain push with
nothing to count passes when run alone, for example as `git push origin feat`. A plain push to a
branch with no open pull request passes only where `gh pr list` can answer: when the lookup fails
(no `gh`, no login, no network in the hook sandbox), the branch is treated as open and the push is
denied past the limit. The agent must not push another way around a refusal: it reports what is
left and stops, and a new message from the user allows another push.

The state lives outside the repository, one file per session, in a per-user directory under the
system temporary area — `contour-push-guard-<uid>` on macOS and Linux, or `$CONTOUR_PUSH_GUARD_STATE_DIR`
when that variable is set. The hooks of one session can run under different file-sandbox modes, and
the temporary area is writable in each of them, so one directory serves them all and one count
cannot split. On a shared machine the name carries your user id, and a directory there that the
current user does not own is refused rather than written through. A temporary directory cleared
during a request resets the count; the guard starts over on the next event.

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
The guard acts only in a checkout that carries `.contour/policy.toml`; a nested repository with no
policy of its own takes the policy of the checkout around it. It never fails the harness: every
entry point exits 0 and prints at most one JSON object, so the exit code is never the signal. Past
the limit a matching command the guard cannot finish judging is denied; under the limit, or with no
match, it says nothing and the command runs.

## Install it

`contour hook install --push-guard {dsh,claude-code}` wires the three events for one harness. It
never touches the `commit-msg` hook and never writes a policy: a checkout without
`.contour/policy.toml` keeps the guard silent, and `contour init` creates a policy.

For Claude Code, the rows are merged into `.claude/settings.json`: every key and hook already there
is kept, a file that cannot be parsed is refused with nothing written, and a second run adds nothing.
A `.claude/` directory or settings file that is a symlink, a broken link included, or a settings file
that is not writable is refused before it is read or overwritten, and the install exits 2 with a
`contour:` message. The refusal is a permission-bit check, so a process running as root can still
overwrite the file.
For DSH, the command writes a hook bundle under `~/.config/contour/push-guard/` — `hooks.json`, a `package.json`
whose bridge dependency is pinned at `0.3.0-rc.1`, and a generated `cordis.patch.yml` — and prints
the command to run:

```console
$ contour hook install --push-guard dsh
push guard bundle written: /home/user/.config/contour/push-guard
next: dsh plugin --profile <name> add ~/.config/contour/push-guard
```

The bundle lives outside any checkout (under `~/.config/contour/push-guard/`), one per user, so it is
written once per machine; the `dsh plugin --profile <name> add` command wires it into each profile
that should run the guard. The wired commands name no checkout, so one installation guards every
checkout in a profile that carries a policy. The bridge pin is exact on purpose: a bridge that
does not match the running DSH mounts nothing and says nothing, which is why the pin stays and
`tools/hook-liveness/` exists for this repository's machine. Reinstalling this Contour writes the
same pin, so a newer DSH needs a Contour release carrying a newer pin, or a manual edit of the
bundle's `package.json` before it is added again. A reinstall also overwrites a hand-edited
`package.json`. A `hooks.json`, `package.json` or `cordis.patch.yml` that is a symlink, not a
regular file, or not writable is refused before anything is written; the `~/.config/contour`
directory itself may be a symlink.

Every wired command ends in `|| exit 0`: the guard refuses through JSON, never the exit code, so an
old or missing `contour` blocks nothing. **The guard needs Contour 1.6.0 or later.** Contour 1.5.0
has neither `hook push-guard` nor the `--push-guard` option: the installer's commands
include `|| exit 0`, so an older CLI exits 0 harmlessly, but hand-wiring without the
fallback would turn exit 2 into a block on every prompt and tool call.  Upgrade the CLI
before wiring.

## Check it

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
an old CLI ready or crashing with 2. The last line is the age of the
newest event any session's state has recorded for this repository: a fresh age shows only that some
session's hooks stamped it, not that the session the doctor runs in is wired. "No hook event has
arrived" does not prove a dead mount either: a shell inside a file sandbox can have a different
`TMPDIR` from the hooks, so it reads a state directory the hooks never write. When there is no
event, the report names the directory it looked in; compare that answer with the hooks' own
directory before concluding the wiring is dead.

## What is refused past the limit

Exactly this: any line that contains the word `git` and, later, the word `push`, as whole words.
So `git commit -m "fix: push count."` and `git log --grep push` are refused too. A command with no
match is let through unread. A matching command runs only when the whole of it is one plain
`git push` line with allow-listed options (`-u`, `--set-upstream`, `-f`, `--force`,
`--force-with-lease`, `--force-if-includes`, `--tags`, `--follow-tags`, `--all`) and a configured
remote; anything else — a `cd`, a second command, a pipe, a redirect, a comment, an option before
`push`, a URL as the remote — is refused unread. Under the limit `git push --dry-run` passes and
counts nothing, but past the limit it is refused unread with the rest: `--dry-run` is not one of
the allow-listed options, and the trial confirmed the refusal live. Past the limit, a command the
guard cannot finish judging in time is refused.

## Wiring it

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
silent in every checkout such a config does not reach; `contour hook doctor` is how a session
tells whether the wiring it runs under is live.

A repository that wires no hook keeps exactly the behavior it had: the limit there stays a skill
rule the agent follows on its own, and `contour check` never enforced it before and still does not.

## Known gaps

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
- **This checkout's wrapper does not deny a push started from outside it.** `tools/gate/push_guard.py`
  acts only when the command's directory belongs to this checkout, so a push to this repository's
  remote run from outside the checkout is not denied here; `contour hook push-guard` wired directly
  acts on any checkout that carries a policy.
- **Refusals of normal pushes.** A clean rebase over an upstream rename of a file the branch
  changed counts as a push, and so does a clean rebase of more than 50 commits; both are refused
  past the limit. Bring the base in with a merge instead (`sync.strategy = "merge"`), which counts 0.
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
  prompt, and only a reason starting with `[contour-gate]` is left alone — this repository's gate
  and its Blusher wrapper write that prefix. Any other Stop hook that blocks resets the count,
  which gives one more push to the same request.
- **No lock on the state file.** Two sessions sharing one state file can lose a count; the follow-up
  is recorded in the runbook.
- **The guarded agent can reset its own count.** The agent's hooks run with its permissions, so it
  can write the state directory, including deleting a state file or setting
  `$CONTOUR_PUSH_GUARD_STATE_DIR` to a fresh directory. The guard catches forgetting, not an agent
  that chooses to defeat it.
- **A cleared temporary directory resets the count.** The state lives under the system temporary
  area so every sandbox mode can write it; the accepted cost is that the temporary area being
  cleared during a request starts the count over.

## What the guard does not judge

Which review findings the user named stays with the skill: `prs.agent_may_address_review` decides
what an agent does with a review, and no code enforces it. The guard only counts and refuses pushes.
