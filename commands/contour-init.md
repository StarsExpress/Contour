---
description: Create Contour's policy, formats and pull-request template in this repository
---

# Contour init

Create Contour's files in this repository, after the user agrees.

1. Run `contour init` from the repository root. Add `--side`, `--method`, `--direct` or `--no-pr` when the repository's workflow calls for them.
2. If `contour` is not installed, install the package pinned to a tag (see the README), or use the skill's fallback: copy `${CLAUDE_PLUGIN_ROOT}/skills/contour/references/scaffold/policy.toml`, `FORMATS.md` and `pull_request_template.md` to `.contour/policy.toml`, `.contour/FORMATS.md` and `.github/pull_request_template.md`; they are the same files `init` writes.
3. Run `contour check --strict` and report the result.
4. If you add the pointer block to `AGENTS.md` or `CLAUDE.md`, append it between `<!-- contour:begin -->` and `<!-- contour:end -->`, only when that marker is absent; never replace the file's text, and name each file before you write it.
5. For a project the user does not own, offer `contour init --stealth` (or, without the CLI, write only `.contour/policy.toml`, `.contour/FORMATS.md` and a `.contour/.gitignore` containing `*`). It leaves no tracked file behind, and it does not replace the project's disclosure rules.

Never write `.contour/` files without the user's agreement.
