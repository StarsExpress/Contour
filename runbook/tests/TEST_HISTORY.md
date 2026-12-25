# TEST_HISTORY — branches, ranges, sync and policy refs against Git

Add tests here when: you change a branch rule, a range, the alignment or sync advice, a policy ref,
what adoption reads from a revision, an exit code a history check returns, or `show` and closed-pipe
handling.

Covers branch naming, the read-only snapshot branches and the temporary
branch rule, a pull-request branch that lacks the default head, a long-lived branch that lags or
diverges with the reset advice, `sync.exempt`, `--commit A..B` and `--new` with their counts, the
co-authors a squash needs, a repository with no commit, `--policy-ref` with its adoption warning and
`--strict` twin, a closed pipe from `show`, and the CLI case showing that only a landed commit is exempt
for its ` (#n)` suffix. The suffix's length rules are in [TEST_COMMITS.md](TEST_COMMITS.md).

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history, because a test that depends on the branch it runs in fails on
the day it is needed.

The commit text lives in [TEST_COMMITS.md](TEST_COMMITS.md), and the basic exit-code contract in
[TEST_SURFACES.md](TEST_SURFACES.md).
