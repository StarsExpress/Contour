# TEST_PUSH_GUARD — what counts as a review push, and what resets the count

Add tests here when: you change `src/contour/push_guard.py` or the `contour hook push-guard`
subcommand, what the count treats as a push, the cursor, or the reset.

Every case builds a real repository with a bare remote and pushes to it, because the count comes from
git's remote-tracking reflog and a mocked git would prove nothing. `gh` is replaced by a shell script
on `PATH` that prints the open pull requests the test wrote, so "had an open pull request" is a fact
of the fixture rather than a mock.

- **Count** — one push of several commits counts 1; a reword, a content, whitespace, CRLF, non-UTF-8
  and binary amend each count 1, each one pushing first and then amending; an amend that only moves
  a line counts 1 although its pair is unchanged; a clean rebase, a rebase over an adjacent upstream
  edit and a sync merge count 0; an empty commit, a push to the pull request's own base, a push to a
  second remote, a fresh clone's first push and a script's push after the pull request opens are
  pinned; two refs in one command, and two pushes to one ref, count 2.
- **Command shape** — a push behind `-u origin HEAD`, a pipe, a subshell, `timeout` and a script all
  count, because the command is never parsed: the reflog is the evidence.
- **Cursor** — a failed git call leaves the cursor, a push without a `PostToolUse` is counted by the
  next `PreToolUse`, a push followed by a failing command counts too, a failed push counts nothing, a
  fetch does not count, a nested repository keeps its own cursor, and a note taken in one repository
  does not judge a push in another; the reflog subject the count rests on (`update by push`, never
  `fetch`) is pinned by name.
- **Reset** — a message resets; a `[contour-gate]` prompt changes neither count nor cursor; a prompt
  outside the checkout or without a policy still resets a counted session.
- **Workdir** — an absolute and a relative `tool_input.workdir` each settle the repository they name;
  the test fails if the field is ignored, since the target is a different repository.
- **Entry point** — a missing, unknown or valueless `--event`, and an extra argument, exit 0 through
  the CLI; `--event=VALUE` and `--root=VALUE` act as their space-separated forms; `--root` without a
  policy in it counts nothing where the same push counts with a policy; the state directory is mode
  0700 and a symlink there is refused.
- **State writes** — a write goes through `os.replace`, and a state file that is a symlink is
  replaced rather than written through.

A test that names a merge makes a merge, and a test that names a Stop gate goes through the guard's
state: the prefix case counts a push, then sends a prompt that starts with the constant.
