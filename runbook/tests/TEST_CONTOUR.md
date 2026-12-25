# TEST_CONTOUR — the product: commit checks and CLI

Add tests here when: you change commit text or a trailer, the punctuation table, a merge subject
placeholder rule, or merge detection.

These tests call the CLI in-process and use a subprocess only for git. Everything else has its own page:
[TEST_POLICY.md](TEST_POLICY.md) for the model, [TEST_HISTORY.md](TEST_HISTORY.md) for branches, ranges,
sync, policy refs and the exit codes their checks return, [TEST_LANDING.md](TEST_LANDING.md) for
pull-request and merge text, [TEST_SCAFFOLD.md](TEST_SCAFFOLD.md) for `init`, stealth and the formats,
[TEST_WORKSPACE.md](TEST_WORKSPACE.md) for `contour work` and `contour archive`, and
[TEST_SURFACES.md](TEST_SURFACES.md) for the hook, plugin, skill copies, bundle and the basic exit-code
contract.

Covers the commit itself: the conventional format, the subject limit and the length rules for a
squash's ` (#n)` suffix, the co-author rules for agents
and for a squash, `[add_period]` for every kind of text, and merge detection read from git's parent
count rather than the subject.

Some cases here reach past the commit: `CommitTest` and `AddPeriodTest` judge merge subjects and
messages, `CoauthorTest` also judges pull-request and landing co-authors, and several of them assert
`policy.validate` on the table they exercise. They move with `test_commits.py`.

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history, because a test that depends on the branch it runs in fails on
the day it is needed.

When a behavior changes, update the paragraph of `ARCHITECTURE.md` that describes it in the same
change, and add or extend the case in the script and page that own the area. A new script is a
deliberate split, one per pull request.
