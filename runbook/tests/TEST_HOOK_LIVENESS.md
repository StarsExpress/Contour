# TEST_HOOK_LIVENESS — the `dsh` wrapper that reports a bridge that cannot match

Add tests here when: you change `tools/hook-liveness/dsh.zsh`, how it reads the runtime or a bridge
version, or what it does before letting the command through.

The wrapper is a shell function, so it is tested as a shell reads it: `zsh -f` sources the tracked
file and calls `dsh`, with a stand-in binary earlier on `PATH` and a throwaway `HOME` holding the
profile tree. `-f` matters: the caller's `~/.zshenv` can put the real `dsh` back in front of the
stand-in. The stand-in reports a version from a file and appends a line to a log, which is how a test
tells "the probe read a version" from "the command was refused": a case that asserts the command ran
reads two lines from the log, the probe's own call and the call the user asked for. On `--version` it
also drains a piped stdin, so the pipe case fails if the probe stops closing its input.

## What is covered

- A matching bridge is silent.
- A stale profile warns even when another profile matches, and names the profile — this catches "web
  is up to date, acp is not", which a single-profile check would miss.
- No bridge at all warns rather than passing for a match. Silence is the failure this tool exists
  against: a hook that never loads looks exactly like a hook with nothing to refuse.
- A manifest that exists but states no `version` warns too, and reads `unreadable`: the failure has
  to survive a half-written package, not only a missing one.
- A bridge directory with no manifest, and a dangling link in its place, are each named even when
  another profile matches: a list built from manifests alone would drop them without a word.
- An unreadable runtime warns as well.
- A relative `DSH_HOOK_BRIDGE` is resolved to a file, not handed to `require` as a module name, so a
  real file is not reported as unreadable, and the warning names the whole path rather than a
  profile, since that route can point outside `~/.dsh/profiles`.

## The wait, which has three outcomes

The wrapper waits for Enter only when both stdin and stderr are terminals, so the three cases are
separate, and each one fails differently:

- **A pipe on stdin and a terminal on stderr.** The warning appears on the terminal, the caller's
  input arrives at the command intact, and nothing waits. This is `echo … | dsh …` from a terminal,
  and the case that used to hang with its prompt hidden.
- **A terminal on stdin and a file on stderr.** The wrapper writes the warning and returns without
  input; the file holds no prompt. Stdin has to be a terminal, or the check on stderr is never tried.
- **Both ends on a terminal.** The process is still running after a short wait, and only Enter lets
  it finish. That is how "it waited" is proved rather than assumed.

Ten cases in all. The three wait cases need a pseudo-terminal and skip where none can
be opened, saying so: some sandboxes have none. Every other case starts its own session, so no child
inherits a controlling terminal and blocks on a real Enter, which would make a local
`python3 scripts/check.py` look frozen.

The two-terminal case waits for the prompt to appear before it asserts the process is still running,
so silence and a prompt it cannot print are told apart. Nine of the ten assert the command ran; the
relative-override case asserts what the warning says instead, because its point is the path.

The whole file skips when `zsh` or `node` is missing: the wrapper is zsh, and it reads a bridge
version with `node -p`.
