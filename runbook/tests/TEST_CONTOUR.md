# TEST_CONTOUR — the product: policy, checks, CLI, workspace, archive

Add tests here when: you change `src/contour/`, including the policy model and its validation, the
branch and commit checks, the scaffold, a CLI exit code, the detached workspace or the archive.

This file is the only place product behavior is tested, and it runs the CLI in a subprocess where the
exit code is the contract. A test that needs a repository builds one in a temporary directory and
removes it afterwards; nothing here reads this checkout's own history, because a test that depends on
the branch it runs in fails on the day it is needed.

The three groups worth knowing:

- **Model and validation** — defaults validate cleanly, an unknown key or a contradictory pair is an
  error, and `work.dir` cannot escape with a relative path.
- **Checks against Git** — branch naming, conventional commits, merge bodies and history ranges, each
  in a throwaway repository with a real commit. Merge detection is here too: a real merge is read from
  its parent count, a sync merge skips the subject template, and a plain commit whose subject reads
  like a merge stays a commit. The detached workspace is here too: a tracked dotfile survives, a
  commit after `start` is not a change, an unmarked directory is refused, and `--mirror` names
  what it removes. The pull-request text is here too: a filled body passes, an
  untouched template is empty, and a comment is not text. Ranges are here too: a bad commit inside `A..B` is named, the same
  commit outside it is silent, an empty range is clean, and `A...B` exits 2. The old
  `.contour/formats.md` name is a warning, and the new one is silent. A range also reports
  its count, and a shallow clone with a missing base exits 2 with the `fetch-depth: 0` hint.
- **Surfaces** — `check`, `show`, `work start/status/apply/discard`, `archive sync/status`, the skill
  copies and the bundle. A plugin without the CLI is covered by the skill's fallback and the
  `/contour-init` command. An unusable policy is here too: an unknown table, a broken file and a wrong type
  all exit 2 before anything is judged. Section labels are here too: a natural heading matches a
  hyphenated label, an empty commit section fails, and a label inside a fence does not count. The
  CI surface is here too: `--policy-ref` reads a revision, a sync merge owes no body, and a squash
  subject drops GitHub's ` (#n)` before the title is judged, and a conventional title survives a free
  commit policy. A ref without a policy uses the working tree for one adoption and then the defaults,
  while an unknown ref still exits 2. A merge body is optional by default. A trunk-only policy is here too: `init --direct` writes `side = "none"` and an
  allowed direct commit, `--only-policy` writes one file, and the shipped formats example passes the
  defaults. A repository must allow one landing path, and a pull-request workflow
  rejects `side = "none"`. An unborn HEAD is here too: `--current` is clean with `checked 0 commit(s)`,
  while `--commit HEAD` still exits 2. The Claude Code manifest names the product version and points at
  `skills/contour/`, and `init` writes `.claude/skills/` with a `CLAUDE.md` block. The exit codes live here too: 2 for a check that cannot run, 1 for a
  violation, 3 for a write that needs `--confirm`.

When a behavior changes, update the paragraph of `ARCHITECTURE.md` that describes it in the same
change, and add or extend the case here rather than in a new script.
