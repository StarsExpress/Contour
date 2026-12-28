# TEST_SCAFFOLD — init, stealth and the generated formats

Add tests here when: you change `contour init`, `--stealth`, the policy template, the pull-request
template, the formats stub or the compatibility warning for the old `.contour/formats.md` name.

Covers `contour init` and everything it writes — the policy file, the pull-request template, the formats
stub, the `AGENTS.md` and `CLAUDE.md` blocks, and the `.agents/skills/` and `.claude/skills/` copies —
together with `--no-pr`, `--side`, `--direct`, `--only-policy`, `--only-skill` and `--no-agents`, running
it twice over an existing tree, and the two trunk-only switches that `side = "none"` implies. Stealth is
here too: the hidden `.contour/` directory, its `.gitignore`, the disclosure reminder, and the case where
the directory is already tracked.

`--only-skill` never creates a copy the repository lacks: it writes into whichever of the two exists,
and exits 2 when neither does, so a stealth or plugin-only setup never gains a tracked tree it was told
not to have.

The generated examples are here too: every shipped example passes its own check, the pull-request
example is a `Title` block and a `Body` block, the merge block follows `merges.method`, a full-width period satisfies `add_period`, a trunk-only policy gets no pull
request or branch block, and the old `.contour/formats.md` name warns while the new one is silent.

Some cases in `tests/test_policy.py` also call `scaffold.init` or `scaffold.render_policy`. They and the
policy rules themselves live in [TEST_POLICY.md](TEST_POLICY.md).

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history.
