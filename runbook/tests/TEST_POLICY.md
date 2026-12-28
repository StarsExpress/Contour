# TEST_POLICY — the policy model: defaults, validation and templates

Add tests here when: you change a default, a validation rule, the template placeholders or the shipped
`references/policy.toml`. Merge subject placeholder rules are the exception: their cases go in
`CommitTest`, in [TEST_COMMITS.md](TEST_COMMITS.md).

Covers the model and its validation: every default validates cleanly, an unknown key, table, language or
type is an error, and so is a contradictory pair. The combinations that decide where a change lands —
one landing path, the side branch, long-lived names, scopes and `sync.after_merge` — are judged here
against the mode each belongs to, and a relative `work.dir` cannot escape while an absolute one outside
the repository is allowed.

Templates are here: a doubled brace is literal, a stray brace is an error, and every template that
validates also compiles. The shipped `references/policy.toml` is rendered from the defaults so it cannot
drift, and the README lifecycle table names every policy section.

An unusable policy is here too: an unknown table, a broken file and a wrong type all exit 2 before
anything is judged, while a warning still exits 0. Loading never mutates the defaults, and neither does
`scaffold.init`.

The review push limit is here too: the old key, the new one, both and neither, a bad value for each, the
note naming the replacement and v2.0.0, `--strict` still passing with the old name, and `show --json`
reporting both names equal to the limit in force. An old key above the default of `1` has the value
named in the note, and at the default it does not; an invalid old key beside a declared new key is only
the note, while an invalid new key is an error; an invalid old key alone reports the error and still
notes the rename.

Other validation cases, and the checks that consume a policy, still sit beside a check in
[TEST_COMMITS.md](TEST_COMMITS.md) or in [TEST_HISTORY.md](TEST_HISTORY.md).

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history.
