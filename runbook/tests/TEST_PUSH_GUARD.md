# TEST_PUSH_GUARD — what counts as a review push, what resets the count, and what is refused

Add tests here when: you change `src/contour/push_guard.py` or the `contour hook push-guard`
subcommand, what the count treats as a push, the cursor, the reset, or the past-limit refusal.

Every case builds a real repository with a bare remote and pushes to it, because the count comes from
git's remote-tracking reflog and a mocked git would prove nothing. `gh` is replaced by a shell script
on `PATH` that prints the open pull requests the test wrote, so an open pull request and its
`createdAt` are facts of the fixture rather than a mock.

- **Count** — one push of several commits counts 1; a reword, a content, whitespace, CRLF, non-UTF-8
  and binary amend each count 1, each one pushing first and then amending; an amend that only moves
  a line counts 1 although its pair is unchanged; a clean rebase, a rebase over an adjacent upstream
  edit and a sync merge count 0; an empty commit, a push to the pull request's own base, a push to a
  second remote, a fresh clone's first push and a script's push after the pull request opens are
  pinned; two refs in one command, and two pushes to one ref, count 2; a rebase of more than 50
  commits counts 1, the size shortcut, and a signed rebase counts 0 under `log.showSignature`; a
  conflicted rebase counts 0 when the commit's own change is kept and 1 when the resolution changes
  it; a pull request is found however many others are open, and a hanging `gh` is asked only once for
  two branches; a clean rebase over a rename in the base counts 1, while the same rename synced with
  a merge counts 0.
- **When the pull request opened** — a script that pushes and opens the pull request in one go counts
  0, because `createdAt` is later than the push's own reflog time.
- **Command shape** — a push behind `-u origin HEAD`, a pipe, a subshell, `timeout` and a script all
  count, because the command is never parsed: the reflog is the evidence.
- **Cursor** — a failed git call leaves the cursor, a push without a `PostToolUse` is counted by the
  next `PreToolUse`, a push followed by a failing command counts too, a failed push counts nothing, a
  fetch does not count, a nested repository keeps its own cursor, a rewritten ref with no merge base
  does not hold the count back, and mirroring an already pushed branch to a second remote counts 0;
  the reflog subject the count rests on (`update by push`, never `fetch`) is pinned by name.
- **A hanging `gh`** — a `gh` that never answers still counts the push and moves the cursor, and the
  lookup returns inside its own 8-second limit rather than the whole event's deadline.
- **Reset** — a message resets; a `[contour-gate]` prompt changes neither count nor cursor; a prompt
  outside the checkout or without a policy still resets a counted session.
- **Workdir** — an absolute and a relative `tool_input.workdir` each settle the repository they name;
  the test fails if the field is ignored, since the target is a different repository.
- **Entry point** — a missing, unknown or valueless `--event`, and an extra argument, exit 0 through
  the CLI; `--event=VALUE` and `--root=VALUE` act as their space-separated forms; `--root` without a
  policy in it counts nothing where the same push counts with a policy; the state directory is mode
  0700, an existing one keeps its mode, and a symlink there is refused; `hook` and `push-guard` as
  two option values do not reach the guard, which needs the adjacent pair.
- **State directory** — the default is a per-user directory under the system temporary area
  (`contour-push-guard-<uid>` on this platform), the name carries the user id where the platform
  has one, and a directory the current user does not own is refused with a reason. A readable
  directory that refuses writes still refuses a push from the stored count at the limit and allows
  one under it; a symlink or another user's directory is never read.
- **Unusable state notice** — an unusable state directory is said once per session as
  `hookSpecificOutput.additionalContext`, naming the event and never a `permissionDecision`, through
  a prompt or a post event; a `pre` stays silent and writes no marker, because the DSH bridge drops
  a PreToolUse context and the warning would be lost; when the marker cannot be written either,
  prompt events warn every time and tool events stay silent; another session gets its own notice;
  an unknown event name stays silent.
- **State check concurrency** — eighty concurrent `state_directory_status` calls all find the
  directory usable, so no probe name is shared.
- **Event stamp and doctor** — a prompt and a `pre` stamp the repository's git common dir into the
  state's `seen` map, the age of a stamped event is small, an unstamped common dir has no age, and
  a garbled state file has neither age nor crash; `contour hook doctor` exits 0 on a ready
  repository (with a stubbed `contour` on PATH, since CI installs none), exits 1 without a policy,
  reports a fresh event's age, reports a `contour` missing from PATH, and names the state directory
  it looked in beside the TMPDIR caveat when no event is found.
- **State writes** — a write goes through `os.replace`, and a state file that is a symlink is
  replaced rather than written through.
- **Deny** — past the limit, through the real CLI: a plain push, `git push --all` with another pull
  request branch ahead, a forced push after an amend with `-f` and with `--force-with-lease`, and
  commands around a push (`cd x && git push`, `git switch dev && git push`, a comment, a `cat <<< x`,
  `if`/`{ }` wrappers, `git --git-dir=/x push`, `git --config-env a=B push`, a commit with a push) are
  each refused as a refusal (`self.denied`), not as any output; a force push after a clean rebase, a
  sync merge, a new branch with no pull request, a new tag with `--tags` and with `--follow-tags`,
  mirroring a pull request branch to a second remote, and deleting a remote branch pass; a failed
  `git rev-parse --git-common-dir` denies; a string limit, a policy that is not UTF-8, and a state
  file that is not UTF-8 all fall back to the default rather than to no guard.

A test that names a merge makes a merge, and a test that names a Stop gate goes through the guard's
state: the prefix case counts a push, then sends a prompt that starts with the constant.
