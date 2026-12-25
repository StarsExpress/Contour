# TEST_SCAFFOLD — init, stealth and the generated formats

Add tests here when: you change `contour init`, `--stealth`, the policy template, the pull-request
template, the formats stub or the compatibility warning for the old `.contour/formats.md` name.

Covers `contour init` and everything it writes — the policy file, the pull-request template, the formats
stub, the `AGENTS.md` and `CLAUDE.md` blocks, and the `.agents/skills/` and `.claude/skills/` copies —
together with `--no-pr`, `--side`, `--direct`, `--only-policy` and `--no-agents`, running it twice over
an existing tree, and the two trunk-only switches that `side = "none"` implies. Stealth is here too: the
hidden `.contour/` directory, its `.gitignore`, the disclosure reminder, and the case where the
directory is already tracked.

The generated examples are here too: every shipped example passes its own check, the merge block
follows `merges.method`, a full-width period satisfies `add_period`, a trunk-only policy gets no pull
request or branch block, and the old `.contour/formats.md` name warns while the new one is silent.

Some cases in `tests/test_contour.py` still call `scaffold.init` or `scaffold.render_policy` — inside
`DefaultPolicyTest`, `PolicyValidationTest`, `DefaultsImmutabilityTest` and `PolicyTemplateTest` — and
stay there for a later split. Some of them judge scaffold output directly: `test_render_round_trips`,
`test_a_neutral_draft_is_omitted_from_init` and `test_the_shipped_template_matches_the_defaults`. The
policy rules themselves live in [TEST_CONTOUR.md](TEST_CONTOUR.md).

A test that needs a repository builds one in a temporary directory and removes it afterwards; nothing
here reads this checkout's own history.
