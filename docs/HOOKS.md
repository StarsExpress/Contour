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

The state lives outside the repository, one file per session, under
`~/.local/state/contour/push-guard` (or `$XDG_STATE_HOME`, or `$CONTOUR_PUSH_GUARD_STATE_DIR`).
A harness that runs hook commands inside a file sandbox may not be able to write there: when the
state directory is unwritable the guard counts nothing, refuses nothing and says nothing. Set
`$CONTOUR_PUSH_GUARD_STATE_DIR` to a writable directory in that case — this repository's own
wiring points it at the temp area, where such sandboxes do allow writes.
The guard acts only in a checkout that carries `.contour/policy.toml`; a nested repository with no
policy of its own takes the policy of the checkout around it. It never fails the harness: every
entry point exits 0 and prints at most one JSON object, so the exit code is never the signal. Past
the limit a matching command the guard cannot finish judging is denied; under the limit, or with no
match, it says nothing and the command runs.

## What is refused past the limit

Exactly this: any line that contains the word `git` and, later, the word `push`, as whole words.
So `git commit -m "fix: push count."` and `git log --grep push` are refused too. A command with no
match is let through unread. A matching command runs only when the whole of it is one plain
`git push` line with allow-listed options (`-u`, `--set-upstream`, `-f`, `--force`,
`--force-with-lease`, `--force-if-includes`, `--tags`, `--follow-tags`, `--all`) and a configured
remote; anything else — a `cd`, a second command, a pipe, a redirect, a comment, an option before
`push`, a URL as the remote — is refused unread. Past the limit, a command the guard cannot finish
judging in time is refused.

## Wiring it

The command reads the harness payload on stdin and answers one JSON object on stdout:

```console
$ echo '{"session_id":"s","cwd":"/repo","tool_input":{"command":"git push"}}' \
    | contour hook push-guard --event pre
```

Register it for the three events in your harness's hook config. Claude Code reads
`.claude/settings.json`; DSH reads a `hooks.json` through the same bridge, which is how this
repository wires its own gate in `tools/gate/hooks.json`. The shape:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "contour hook push-guard --event prompt" }] }
    ],
    "PreToolUse": [
      {
        "matcher": "bash|Bash",
        "hooks": [{ "type": "command", "command": "contour hook push-guard --event pre" }]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "bash|Bash",
        "hooks": [{ "type": "command", "command": "contour hook push-guard --event post" }]
      }
    ]
  }
}
```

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

## What the guard does not judge

Which review findings the user named stays with the skill: `prs.agent_may_address_review` decides
what an agent does with a review, and no code enforces it. The guard only counts and refuses pushes.
