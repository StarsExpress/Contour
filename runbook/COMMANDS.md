# Commands

> **Load when:** you are about to run, install, pack or wire something and want the command that is
> worth running rather than the first one that works.

Run everything from the repository root unless a command says otherwise.

## The Gate

```bash
python3 scripts/check.py          # everything CI runs, in order; this is what "done" means
python3 scripts/check.py --fast   # skill copies, unit tests, style: what the mid-turn hook runs
```

Exit 0 is the only clean result. A failing step prints `-- <step> failed` and the script ends with
`failed: <steps>`; a missing tool is one of those failures. Install the development tools first:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

The gate hook runs the checks under `.venv/bin/python3` when that file exists, so Blusher is found
without `PATH` surgery. The commands above work with your own interpreter as long as it carries
Blusher.

## Scaffold A Repository

```bash
PYTHONPATH=src python3 -m contour init                       # short-lived side branches
PYTHONPATH=src python3 -m contour init --side long-lived --long-lived dev
contour init --direct                    # allow commits on the trunk; side and PR settings unchanged
contour init --no-pr                     # forbid pull requests; trunk-only policy, no PR template
contour init --only-policy               # write only .contour/policy.toml
contour init --no-template --no-agents   # skip the PR template and the agent pointers
contour init --stealth                   # only .contour/ files, ignored in this clone only
PYTHONPATH=src python3 -m contour init --dry-run
```

`init` writes the policy (skipped when it exists), a starting `.contour/FORMATS.md` (kept when it
exists), the skill at `.agents/skills/contour/` and `.claude/skills/contour/`, the pull-request
template and the `AGENTS.md`/`CLAUDE.md` blocks. `--no-pr` forbids pull requests, commits straight to
the trunk, and leaves the template and the `[prs]`, `[merges]` and `[sync]` sections out. `--side long-lived` needs at least one `--long-lived`
name; without it the command exits 2 and writes nothing. `--stealth` writes only `.contour/policy.toml`, `.contour/FORMATS.md` and a
`.contour/.gitignore` containing `*`, so the folder ignores itself, and prints a reminder that the policy
should mirror the project's conventions and that hiding files is not a substitute for its disclosure
rules.

## One Step At A Time

```bash
python3 -m unittest discover -s tests          # the suite, with nothing else
python3 -m blusher check .                     # appearance only
python3 scripts/sync_skill.py --check           # generated skill copies match skills/contour/
python3 scripts/sync_skill.py                   # regenerate both copies after editing the skill
node scripts/check_plugin.mjs                  # the bundle registers the skill, body and description
```

`node` is optional: without it `check.py` skips the bundle step and says so. Every other step fails
when its tool is missing.

## The Product, From The Source Tree

```bash
PYTHONPATH=src python3 -m contour show
PYTHONPATH=src python3 -m contour check --branch feat/runbook
PYTHONPATH=src python3 -m contour check --commit origin/main..HEAD --strict
PYTHONPATH=src python3 -m contour check --commit HEAD --json
PYTHONPATH=src python3 -m contour check --new            # commits the default branch lacks
PYTHONPATH=src python3 -m contour check --sync          # long-lived branches can fast-forward
PYTHONPATH=src python3 -m contour check --policy-ref origin/main --commit origin/main..HEAD
PYTHONPATH=src python3 -m contour check --message draft.txt --as commit
PYTHONPATH=src python3 -m contour check --message merge.txt --as merge
```

`check` exits 0 clean, 1 on violations and 2 when it cannot run -- no repository, an unreadable policy,
an unknown key. `--strict` turns warnings into failures; do not start with it, tighten once clean.

## The Commit Hook

```bash
contour hook install            # write .git/hooks/commit-msg; opt in
contour hook install --force    # replace a hook the repository already had
```

The hook runs `contour check --message "$1" --as commit` before the commit exists, so a message that
fails makes git abort the commit. It is the one place Contour blocks a commit, and only because the
repository asked for it; remove `.git/hooks/commit-msg` to opt out. If `contour` is not on `PATH`, the
hook exits 0 rather than blocking every commit.

## The Detached Workspace

```bash
PYTHONPATH=src python3 -m contour work start      # only where work.mode = "detached"
PYTHONPATH=src python3 -m contour work status     # what apply would do; never writes
PYTHONPATH=src python3 -m contour work apply --confirm
PYTHONPATH=src python3 -m contour work discard
```

`apply` without `--confirm` prints the plan and exits 3. Never run a Git command inside the workspace:
it has no repository of its own.

## The Gate Hooks

```bash
python3 scripts/setup_gate.py                 # writes tools/gate/cordis.patch.yml for this checkout
dsh plugin --profile web add ./tools/gate     # then install the bundle from the Plugins page
```

By hand, with the payload the bridge sends:

```bash
echo '{"session_id":"manual","cwd":"'"$PWD"'"}' | python3 tools/gate/gate.py
echo '{"session_id":"manual","cwd":"'"$PWD"'"}' | python3 tools/gate/gate.py --mark
```

A clean stop prints nothing. A failing stop prints one JSON object -- `{"decision": "block", ...}` the
first time, `{"systemMessage": ...}` afterwards -- and exits 0 either way.

The appearance hook is a separate bundle (`tools/blusher-hooks`), installed the same way:

```bash
python3 scripts/setup_blusher_hooks.py
dsh plugin --profile web add ./tools/blusher-hooks
```

The start check is not a bundle and installs nothing; it is one zsh function sourced from
`~/.zshrc`, which compares every bridge under `~/.dsh/profiles` with the runtime:

```bash
source /path/to/Contour/tools/hook-liveness/dsh.zsh
DSH_HOOK_BRIDGE=/path/to/package.json dsh --version   # one profile instead of all of them
```

## The Documentation Site

```bash
cd docs
npm ci              # once, and after the lock file changes
npm run dev         # live preview
npm run build       # what the deploy workflow builds; the gate does not run it
npm run preview     # serve the built site
```

## The Wheel

```bash
python3 -m pip wheel --no-deps --wheel-dir dist .
python3 -m zipfile -l dist/*.whl | grep contour/
```

The wheel carries `src/contour/`, the skill inside it, and none of `tools/`, `runbook/` or `docs/`. The gate
builds and inspects the same archive, but from a temporary copy of the tree, so a read-only checkout
still runs the step; this command is for producing a wheel you want to keep.
