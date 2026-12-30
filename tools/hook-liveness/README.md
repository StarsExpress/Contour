# hook-liveness

A `dsh` wrapper that says when the hook bridge cannot match the runtime.

It is not the product and it is not part of the gate. It is one shell function for the owner's
`~/.zshrc`, because the failure it catches is silent and profile-wide.

## Why

`@deepseek-ai/dsh-hooks-claude-code` pins its DSH peers to one exact version, so a profile that holds
the bridge from one release mounts nothing on another: every hook row goes inactive and nothing says
so. On 2026-12-29 that is what happened here — the runtime was `0.3.0-rc.1`, the profile held
`0.2.2-rc.5`, and the Stop gate, the Blusher marker and the Primer row all disappeared without a word.
A hook that does not load behaves exactly like a hook with nothing to refuse.

On the owner's machine on 2026-12-30 the profile held one copy of the bridge, at
`<profile>/node_modules/@deepseek-ai/`, shared by every repository that uses it. Only that level is
scanned: a copy nested under a bundle is not compared.

## Use

Source it after whatever puts `dsh` on `PATH`:

```sh
source /path/to/Contour/tools/hook-liveness/dsh.zsh
```

From then on `dsh` compares two versions before it starts anything. Every profile under
`~/.dsh/profiles` is checked, because a stale copy in one of them hides the hooks that profile
would mount, and a repository cannot tell which profile launched it. A profile with no bridge
directory is skipped: it mounts no hook through one, so it has nothing to compare. A bridge directory
with no readable manifest, or a dangling link in its place, is reported as `unreadable`.

When a version differs, or a copy cannot be read, the wrapper prints one line and asks for Enter
only where the prompt can be seen and answered — both stdin and stderr are terminals. `Ctrl-C`
cancels. A piped command keeps its input and is never asked, and neither is a run whose stderr
goes to a file or a pipe, so nothing can block on a prompt nobody could read.

```text
⚠️  DSH hook bridge mismatch: runtime=0.3.0-rc.1; bridge=0.2.2-rc.5 (acp). Hooks may not run.
Press Enter to run anyway, Ctrl-C to cancel.
```

Every problem is separated by `; `. A version that cannot be read is written `unreadable`, and so is
a manifest without a `version` field; a home holding no bridge at all reads `bridge=unreadable (no
profile holds a bridge)`.

`DSH_HOOK_BRIDGE` checks one package file instead, and a relative path is resolved first. A warning
from that route names the whole path rather than a profile, since the file need not sit in one:

```sh
DSH_HOOK_BRIDGE=~/.dsh/profiles/acp/node_modules/@deepseek-ai/dsh-hooks-claude-code/package.json \
  dsh --version
```

## What it does not do

It compares versions only. A match shows the bridge can mount, not that a hook fires: a `hooks.json`
with a wrong matcher, or a row switched off, is still silent, and only a real event proves otherwise.

A background launch is not handled. `dsh … &` from an interactive shell keeps the terminal as its
stdin, so on a mismatch the wrapper asks for Enter from a job that no longer holds the terminal
and the job can be suspended with `SIGTTIN` instead of starting. Run `dsh` in the foreground when
the versions differ.

It also does not repair the pin. The bundles in this repository pin the bridge exactly, which is
deliberate; the two alternatives were tried on 2026-12-30 and neither is safe:

| Route | Result |
|---|---|
| An open range, `>=0.3.0-rc.1` | Resolved `0.3.0-rc.5`, whose peers pin `0.3.0-rc.5`, so a `0.3.0-rc.1` runtime refuses it. It fails later, with less warning. |
| A `peerDependencies`-only manifest | Installs cleanly only when the profile itself pins the bridge, which moves the pin into this machine's profile. |

So the pin stays exact, and this wrapper is what notices a forgotten one after a DSH upgrade. The
reasoning is recorded in `runbook/DECISIONS.md`.

## Test

`tests/test_hook_liveness.py` sources the tracked file in `zsh -f` with a stand-in `dsh` earlier on
`PATH` and a throwaway `HOME` holding the profile tree. Ten cases: a match, a stale profile beside
a fresh one, no bridge at all, a manifest with no version field, a half-installed bridge beside a
good one, an unreadable runtime, a relative override, and the three shapes of the wait — piped stdin with a terminal on stderr, a
file on stderr, and both ends on a terminal.
The first and the last in the file need a pseudo-terminal and skip where none can be opened. The
rest start their own session, so no child inherits a controlling terminal and waits for a human.
Nine of the ten assert the command ran; the relative-override case asserts what the warning says
instead. The whole file skips where `zsh` or `node` is missing.
