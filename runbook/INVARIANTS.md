# Invariants

> **Load when:** you are starting a task (read "Working Rules"), or a change might touch a rule that
> must never break (read the table).

The rules below are acceptance checks, not background reading: if a change could affect one, verify it
before reporting done. "Coverage" names what enforces it today; "none, by design" says why no test
exists, so that row is checked by hand.

## Working Rules

Every task follows these, in this order.

- **Order of work**: explore (read-only) -> discuss in `runbook/discussions/` -> the owner decides and
  moves that file to `next_steps/` -> implement -> verify -> report. A task whose premise contradicts
  the code or this runbook stops and reports; it is never redesigned on the way.
- **What to work on**: only the file in `next_steps/` that the owner names. Never act on anything in
  `discussions/`; nothing there is decided. A request the owner makes in conversation is a work order
  too; write it into `next_steps/` before implementing it.
- **Done means the gate passes**, over the whole repository and never a single test script:
  `python3 scripts/check.py`. CI runs the same script on Python 3.11, 3.12, 3.13 and 3.14.
- **The product boundary is `src/contour/`**. `tools/`, `runbook/`, `scripts/`, `tests/` and `docs/` never ship.
  The gate is development tooling; the product is the policy model and the checks it applies.
- **Tests**: add the test where `runbook/tests/INDEX.md` points. A new test script ships with its
  `runbook/tests/<STEM>.md` and its row in that table, in the same change; the gate fails otherwise
  (`tests/test_runbook.py`).
- **Code style**: the rules are `python3 -m blusher check .`, configured by `[tool.blusher]` in
  `pyproject.toml`. A finding is fixed in the code; no override and no `# noqa` hides one.
- **Fail closed**: a check that could not run is reported as a failure, never as clean, and a missing
  tool is a failed step. Two tests are the exceptions, and each skip shows in the run: without Node
  the bundle smoke test is skipped, and without Node or `zsh` the `dsh` wrapper tests are.
- **Say what you could not verify**: a real DSH session after a profile change, a Windows path, a
  repository where the gate bundle is not installed.
- **This machine's configuration is not code**: do not change a DSH profile or install a bundle unless
  the owner asks for that specific change.
- **Record decisions** in `DECISIONS.md` with the reason; how the thing works goes to
  `ARCHITECTURE.md`. Never record either in `AGENTS.md`.
- **Serve the next agent**: a behavior change updates `ARCHITECTURE.md` and the matching
  `runbook/tests/TEST_*.md` in the same change, and removes the `next_steps/` file once the owner
  confirms the work is done.

## The Rules That Must Stay True

| # | Invariant | Detail | Coverage |
|---|---|---|---|
| 1 | The gate is `scripts/check.py`, and it runs every step in order. Exit 0 is the only clean result. | `ARCHITECTURE.md`, "The Check Pipeline" | the gate itself, and `.github/workflows/ci.yml`; none by design, because a test that exercised the gate would be the gate |
| 2 | `--fast` never runs a step the full gate does not run, and always runs fewer. | `ARCHITECTURE.md`, "The Check Pipeline" | `tests/test_gate.py::GateDefinitionTest::test_the_fast_subset_is_part_of_the_full_gate` |
| 3 | The wheel carries `src/contour/` with the skill inside it, and never `tools/`, `runbook/` or `docs/`. | `ARCHITECTURE.md`, "Boundaries" | `scripts/check.py`, the wheel step |
| 4 | The canonical skill lives in `skills/contour/`; the package, bundle and repository copies are generated and never drift. `.contour/FORMATS.md` is the repository's own worked examples: it overrides the shipped reference and is deliberately not a copy. | `ARCHITECTURE.md`, "The Skill Copies" | `scripts/check.py`, the skill step (`scripts/sync_skill.py --check`) |
| 5 | Every test script has a page in `runbook/tests/`, every page has a script, and `INDEX.md` links each page in both directions. | `README.md`, "Keeping This Folder Healthy" | `tests/test_runbook.py::RunbookDocumentTest::test_every_test_script_has_a_page`, `::test_every_page_has_a_test_script`, `::test_every_page_is_listed_in_the_index`, `::test_every_index_link_points_at_a_real_page` |
| 6 | A plan file opens with a title, a blank line and a one-line summary; `AGENTS.md` stays an entry point into this folder; `ARCHITECTURE.md` keeps its diagrams. | `README.md`, "The Two Phases" | `tests/test_runbook.py::test_every_plan_file_opens_with_a_title_and_a_summary`, `::test_the_agents_file_points_at_the_runbook`, `::test_the_architecture_page_keeps_its_diagrams` |
| 7 | The hook always exits 0 and prints at most one JSON object; the exit code is never the signal. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::GateCommandTest` |
| 8 | The hook acts only inside a checkout carrying `.contour/policy.toml` and `scripts/check.py`, and a stop from a subdirectory resolves to that root. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::test_a_stop_from_a_subdirectory_finds_the_root`, `::test_a_directory_without_the_opt_in_is_left_alone`, `::test_outside_a_checkout_the_hook_is_silent` |
| 9 | A Stop blocks once per distinct failure, warns while the failure is unchanged, stops blocking after five blocks, and forgets everything on a clean stop. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::test_a_failure_blocks_and_shows_the_output`, `::test_the_same_failure_only_warns`, `::test_a_different_failure_blocks_again`, `::test_the_cap_stops_the_sixth_block`, `::test_a_clean_stop_forgets_the_failure` |
| 10 | The failure signature ignores line and column numbers, so an edit that only moves a finding is not a new block. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::test_line_numbers_do_not_change_the_signature` |
| 11 | The mid-turn hook reports and never blocks. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::test_a_mid_turn_failure_warns_and_never_blocks` |
| 12 | Inside the agent harness the product refuses one thing only: a push past `prs.max_pushes_per_request`, and only where `contour hook push-guard` is wired. The other refusal is opt-in at the Git level: the `commit-msg` hook from `contour hook install` rejects a non-compliant message before the commit exists. No hook in this repository runs `contour check`, and no product command is a stop gate. | `README.md`, "Design notes"; `docs/HOOKS.md` | `tests/test_push_guard.py::DenyTest`, `tests/test_gate.py::PushGuardWrapperTest` |
| 13 | A policy defaults to valid, an unknown key or a contradictory pair is an error, and the only file read is `.contour/policy.toml` at the repository root. | `ARCHITECTURE.md`, "The Policy Pipeline" | `tests/test_policy.py`, the policy cases (`test_defaults_validate_cleanly`, `test_unknown_key_is_rejected`) |
| 14 | Exit codes are 0 clean, 1 violations, 2 cannot run, 3 a write that needs `--confirm`. 2 and 3 never mean clean. | `ARCHITECTURE.md`, "The Policy Pipeline" | `tests/test_surfaces.py::CliExitCodeTest::test_a_missing_policy_exits_two`, `::test_a_violation_exits_one`; exit 3 by `tests/test_workspace.py::WorkTest::test_apply_refuses_without_confirmation` |
| 15 | The gate bundle is installed per profile but bounded per repository: outside this checkout it is silent. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::test_outside_a_checkout_the_hook_is_silent` |
| 16 | Blusher findings are fixed, never accepted into an override or the baseline. | `pyproject.toml`, `[tool.blusher]` | `scripts/check.py`, the style step |
| 17 | The tracked `hooks.json` names the checkout through `${CLAUDE_PROJECT_DIR}` and carries no absolute path; only the generated patch does. | `ARCHITECTURE.md`, "The Gate" | `tests/test_gate.py::HookWiringTest::test_the_hook_config_uses_the_project_dir_and_no_absolute_path` |
| 18 | With `sync.after_merge = "fast-forward"` on a long-lived side, a long-lived branch the default branch is ahead of is an error, and a diverged branch is an error; remote-tracking refs are used when present. | `ARCHITECTURE.md`, "The Policy Pipeline" | `tests/test_history.py::SyncStateTest` |
| 19 | In `sync.after_merge = "reset"`, a diverged long-lived branch is told to reset only when its tree equals the trunk's; content the trunk lacks is reported as "inspect before resetting". | `DECISIONS.md`, the reset rows | `tests/test_history.py::SyncStateTest::test_reset_advice_checks_the_content_first` |
| 20 | The interfaces in README "Stability" (documented policy keys, CLI, exit codes, `--json` keys) are the promise; removing or changing one needs a major, with a deprecation notice first. The recorded exceptions, approved by the owner and stated in "Stability", are the review push limit's default and counting, and 1.3.1's narrowing of `prs.agent_may_address_review = "always"`. | `README.md`, "Stability"; `CHANGELOG.md` | none, by design: the promise is about future changes, and `CHANGELOG.md` is the record |
| 21 | `branch.snapshots` names read-only record branches: `check_branch` refuses one, a policy that puts `branch.default` or a `long_lived` branch in the list is an error, and a name matching `branch.naming` warns that it is never deleted. | `POLICY.md`, the `branch` table | `tests/test_history.py::SnapshotBranchTest` |
| 22 | The skill version notice is stderr-only and never a finding: no exit code, `--strict` result, count or stdout byte changes, and the skill's version line equals `__version__`. | `ARCHITECTURE.md`, "The Policy Pipeline"; `DECISIONS.md`, the notice row | `tests/test_surfaces.py::VersionNoticeTest` and `::SkillVersionTest` |
| 23 | The review push limit comes from `prs.max_pushes_per_request`, or from `prs.single_attempted_address_max_steps` until v2.0.0; the old name is a note, the new name wins when both are set, and `show --json` prints both equal to the limit in force. | `ARCHITECTURE.md`, "The Policy Pipeline"; `DECISIONS.md`, the push-limit row | `tests/test_policy.py::PolicyValidationTest`, the review push limit cases |
| 24 | A change that alters behavior edits the `docs/` page that describes it, in the same pull request. | `ARCHITECTURE.md`, "The Documentation Site" | none, by design: no test can tell whether prose still describes the behavior |
| 25 | Every install pin in `README.md` and `docs/*.md` names `__version__`. | `DECISIONS.md`, the pin row | `tests/test_surfaces.py::InstallPinTest` |
| 26 | The `dsh` wrapper warns when any profile's hook bridge cannot match the runtime and never refuses the command; an unreadable bridge warns rather than passing for a match; it waits for Enter only when stdin and stderr are both terminals, so a piped command keeps its stdin and a redirected one cannot hang. A background `dsh … &` is not covered: it keeps the terminal as its stdin, so on a mismatch the job can be suspended with `SIGTTIN` rather than started. | `tools/hook-liveness/README.md` | `tests/test_hook_liveness.py`, skipped where `zsh` or `node` is missing |
