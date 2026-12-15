# TEST_RUNBOOK — the runbook's shape

Add tests here when: you change the runbook's layout, the test index, the page-per-script rule or the
diagram count.

This file is the one that fails when a page is missing, orphaned or unlinked; it also keeps
`discussions/` and `next_steps/` skimmable with `head -n 3`, pins the architecture diagrams, and
checks that `AGENTS.md` still points at the runbook. It is deliberately about shape, not content: a
page can be wrong and still pass, which is why `INVARIANTS.md` says the code wins.
