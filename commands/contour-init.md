---
description: Create Contour's policy, formats and pull-request template in this repository
---

# Contour init

Create Contour's files in this repository, after the user agrees.

1. Run `contour init` from the repository root. Add `--side`, `--method`, `--direct` or `--no-pr` when the repository's workflow calls for them.
2. If `contour` is not installed, install the package pinned to a tag (see the README), or use the skill's fallback: copy `${CLAUDE_PLUGIN_ROOT}/skills/contour/references/scaffold/policy.toml`, `FORMATS.md` and `pull_request_template.md` to `.contour/policy.toml`, `.contour/FORMATS.md` and `.github/pull_request_template.md`; they are the same files `init` writes.
3. Run `contour check --strict` and report the result.

Never write `.contour/` files without the user's agreement.
