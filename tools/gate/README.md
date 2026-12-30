# gate

This repository's own gate, as two hooks: a fast check after a write, and the full check on Stop.

It is not the product. `src/contour/` checks a repository's *version-control policy* and never blocks
an agent; this folder checks *this checkout's code* and is development tooling only. The wheel does
not carry it.

| File | Tracked? | What it is |
|---|---|---|
| `gate.py` | yes | the decision engine: run `scripts/check.py`, block once per distinct failure, warn, cap, forget on clean |
| `hooks.json` | yes | the two events, addressed through `${CLAUDE_PROJECT_DIR}` so the file is portable |
| `package.json` | yes | the bundle manifest, pinning the bridge and its protocol at `0.3.0-rc.1`; it needs a DSH `0.3.0-rc.1` host exactly |
| `README.md` | yes | this page |
| `cordis.patch.yml` | no | generated: the profile row with absolute paths |

## The two events

- **`PostToolUse` (`write|edit`) → `gate.py --mark`.** Runs skill copies, unit tests and style
  (`scripts/check.py --fast`). A failure is posted as `hookSpecificOutput.additionalContext`, the
  Claude Code shape both hosts read; it never blocks, because stopping an agent mid-write strands
  work it can still finish in the next step.
- **`Stop` → `gate.py`.** Runs the whole list, including the bundle smoke test and the wheel build.
  A failure blocks the stop with the tail of the output. The second stop on the same failure only
  warns, and five blocks since the last clean stop is the cap, so a file the agent cannot fix costs a
  warning rather than a trapped session. The warning is a `systemMessage`, which Claude Code shows;
  DeepSeek Harness's bridge logs and ignores that field, so there the Stop is simply allowed.

## Install

```sh
python3 scripts/setup_gate.py                 # writes cordis.patch.yml for this checkout
dsh plugin --profile web add ./tools/gate
```

Then install the bundle from the DSH Plugins page, or use the command the script prints. The bridge
reads its hook config once when the plugin loads, so reinstall after editing `hooks.json`.

The bridge runs the hooks under the session's directory, and a bundle is installed per profile rather
than per repository. `gate.py` therefore acts only when that directory sits inside a checkout carrying
both `.contour/policy.toml` and `scripts/check.py`; in every other repository it prints nothing and
exits 0.

The checks run under `.venv/bin/python3` when the checkout has one, because Blusher is installed
there and the system interpreter does not carry it. Without a venv the gate still runs, and reports the
missing Blusher as a failure rather than a clean result.

## Run it by hand

```sh
echo '{"session_id":"manual","cwd":"'"$PWD"'"}' | python3 tools/gate/gate.py
echo '{"session_id":"manual","cwd":"'"$PWD"'"}' | python3 tools/gate/gate.py --mark
```

A clean stop prints nothing and exits 0. A failing stop prints one JSON decision and exits 0 either
way; the exit code is never the signal, so a hook crash cannot look like a finding.
