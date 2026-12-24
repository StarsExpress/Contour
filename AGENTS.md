# Contour

Read `runbook/INVARIANTS.md` in full before any task: it holds the working rules and the rules that must
stay true. Read it again after a compaction; a summary of an earlier conversation is not a substitute,
and a rule recalled from memory may be incomplete. Then `runbook/README.md` routes you to the page for
the task at hand.

<!-- contour:begin -->
## Version control

This repository declares how commits, branches, pull requests and merges are done in
`.contour/policy.toml`, and `.agents/skills/contour/SKILL.md` explains how to apply it.
Read the policy before the first commit, before opening a pull request, and before merging.
Do not substitute general defaults for the values it declares.
<!-- contour:end -->

## Done means

```sh
python3 scripts/check.py
```

over the whole repository, never a single test file. A new test script ships with its page in
`runbook/tests/` and its row in `runbook/tests/INDEX.md`, in the same change.

## After a commit or a pull request

Stop after the push or after opening the pull request, not between the commits of one task. Review
comments, from bots or people, are information, not work orders. Summarize each
finding with whether you agree and why, then wait. Change code only for the findings the owner names.
This is `prs.agent_may_address_review = "on_request"` in the policy.

## Boundaries

- **The product is `src/contour/`.** `tools/`, `runbook/`, `scripts/` and `tests/` are development
  tooling and never ship; the wheel check asserts both halves.
- **Blusher** (`[tool.blusher]` in `pyproject.toml`) owns appearance: format, style and names that a
  formatter cannot see. Fix findings; do not add overrides or `# noqa` to hide them. It is pinned by
  tag in `requirements-dev.txt`; do not unpin it to get a green build.

This repository is public and MIT licensed, so there is no private half to guard and no leak checker.
