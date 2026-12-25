# TEST_LANDING — pull-request and merge text, judged before it exists

Add tests here when: you change how `check --message` reads its arguments (`--as`, `--commit`, stdin),
or what `check_pr_text` and the `--as` drafts judge — the title, the body sections, the section labels
they share with commits, or the policy warning and scaffold output that follow `merges.method`.

The four classes here cover: a title follows the pull request's own scope and format rules, a body must
fill every section the policy names, and a label written as a heading or as `Summary:` meets the policy
spelling through one normalizer. A landing message is judged by the kind the caller names before the
commit exists, and a kind that cannot apply — a merge under `method = "rebase"` — exits 2.

The normalizer is shared, so the commit-side cases live here too: an empty commit section fails and a
label inside a fence does not count. `LandingMessageTest` also owns what the method decides outside the
message itself: the warning a squash policy raises about `merges.message_body_required`, the subject
default that follows the method, and the `.contour/policy.toml` that `scaffold.init` writes for each
method.

Some cases that call `check_pr_text` or `check_merge_message` live in `tests/test_commits.py`; the rest
of the commit rules are on [TEST_COMMITS.md](TEST_COMMITS.md).

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history.
