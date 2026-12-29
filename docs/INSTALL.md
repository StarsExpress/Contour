# Install

Three installs are supported, and nothing else. The package is the CLI and the checker; the plugins
register the skill globally. A plugin writes nothing into a repository: the policy,
`.contour/FORMATS.md` and the pull-request template come from `contour init`, or from the skill's
fallback, which copies the shared scaffold after the user agrees.

## Requirements

- Python 3.11 or later, for the CLI.
- `gh`, for the pull-request and merge procedures, which assume GitHub. Branch, commit and sync checks work in any clone.

## Skill and CLI version alignment

> [!IMPORTANT]
> - **Highly recommended to install the skill and the CLI at the same version.**
> - At the very least, **keep them on the same major, with the skill never older than the CLI**. An older skill does not know the keys and options a newer CLI has.
> - A newer skill is fine, with one exception: if it writes a key the older CLI doesn't know, `check` exits `2`.
> - `contour check` prints the skill version it expects at each run's start. See [The version notice](./cli#the-version-notice).

## Python package

Pinned to a tag, so rules change only when you decide:

```bash
# With uv:
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
# Or with pip:
pip install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

> [!WARNING]
> Do not `pip install contour` from PyPI: that name belongs to an unrelated project.

## DeepSeek Harness plugin

The skill, globally, without cloning this repository:

```text
# Pin a tag (easy to read):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#v1.5.0&path:/plugin"

# Pin a commit (cannot move):
dsh plugin --profile web add "git+https://github.com/StarsExpress/Contour.git#<full-40-char-sha>&path:/plugin"
```

Replace the tag or the full commit hash with the release you want. `pnpm` reads the `plugin/`
subdirectory from its own store, so `git` must be on `PATH`, but no clone or `cd` is needed.

## Claude Code plugin

The same skill, through the marketplace manifest at the repository root. Type these inside Claude
Code, not in a shell:

```text
/plugin marketplace add StarsExpress/Contour
/plugin install contour@contour
```

## After installing a plugin

Tell your agent "set up Contour in this repository": it asks before writing, copies the shared
`.contour/policy.toml`, `.contour/FORMATS.md` and pull-request template, then you edit the policy
together and `contour check --strict` reports what still departs.

## Updating

Move the CLI pin and the plugin pin together. A repository's own skill copy can take precedence over the plugin's, so refresh it too:

```bash
contour init --only-skill --force
```

> [!WARNING]
> Keep `--only-skill`. `--force` alone also overwrites `.contour/policy.toml`.

A plugin-only or [stealth](./stealth) setup has no repository copy to refresh.

Next: [Getting Started](./getting-started) walks through the first run.
