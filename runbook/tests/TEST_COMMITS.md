# TEST_COMMITS — commit text, trailers and punctuation

Add tests here when: you change the commit format, a trailer, `[add_period]`, a merge subject
placeholder rule, or how a merge is detected.

Covers `check_commit` and `check_merge_message`, directly and through `check`: the conventional format
and the subject limit, the length rules for a squash's ` (#n)` suffix, the co-author rules for agents and
for a squash, `[add_period]` for every kind of text, the placeholder rules for a merge subject, and
merge detection read from git's parent count rather than the subject. A landed squash commit keeps the
`commits` rules with two allowances — the ` (#n)` suffix dropped before every subject rule, and `###`
headings read as sections, with a `Label:` section kept when only the headed reading rejects it — and
`SquashLandingTest` states what still fails under them; the CLI case
showing that only a landed commit is exempt from the suffix lives in
[TEST_HISTORY.md](TEST_HISTORY.md). Some cases also check pull-request co-authors and assert
`policy.validate` on the table they exercise.

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history, because a test that depends on the branch it runs in fails on the
day it is needed.

This closes the split that emptied `test_contour.py`: each area the old file held now has its own page,
listed in [INDEX.md](INDEX.md).
