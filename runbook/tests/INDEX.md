# Test index

> **Load when:** you are about to add or change a test and need to know which file it belongs to.

One page per test script. A new script needs its page here and a row in the table, in the same change;
`tests/test_runbook.py` enforces both directions.

| If you are about to... | Read |
|---|---|
| Change commit text, a trailer, the punctuation table, a merge subject placeholder rule or merge detection | [TEST_COMMITS.md](TEST_COMMITS.md) |
| Change a branch name, a range, the align or sync advice, a policy ref, adoption, an exit code a history check returns, or `show` and closed-pipe handling | [TEST_HISTORY.md](TEST_HISTORY.md) |
| Change a policy default, a validation rule, a template or the shipped `references/policy.toml` (not merge subject placeholder rules) | [TEST_POLICY.md](TEST_POLICY.md) |
| Change the pull-request text, `check --message` arguments or an `--as` draft | [TEST_LANDING.md](TEST_LANDING.md) |
| Change `contour init`, `--stealth`, the policy, pull-request and formats files it writes, or the old `.contour/formats.md` name warning | [TEST_SCAFFOLD.md](TEST_SCAFFOLD.md) |
| Change `contour work` or `contour archive` | [TEST_WORKSPACE.md](TEST_WORKSPACE.md) |
| Change the hook, plugin, skill copies, the skill version line, the notice `check` prints, bundle, the install pins in README and `docs/` or the basic exit-code contract | [TEST_SURFACES.md](TEST_SURFACES.md) |
| Add a shared test helper | [SUPPORT.md](SUPPORT.md) |
| Change the gate hook, its decision, its state or its JSON | [TEST_GATE.md](TEST_GATE.md) |
| Change the review push guard's count, its cursor, its reset or its past-limit refusal | [TEST_PUSH_GUARD.md](TEST_PUSH_GUARD.md) |
| Change the `dsh` wrapper that reports a hook bridge which cannot match the runtime | [TEST_HOOK_LIVENESS.md](TEST_HOOK_LIVENESS.md) |
| Change the runbook's shape, this table or the test-to-page rule | [TEST_RUNBOOK.md](TEST_RUNBOOK.md) |
