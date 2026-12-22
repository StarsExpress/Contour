# Contour for DeepSeek Harness

This bundle registers the `contour` skill globally. It installs neither the CLI nor any file in a
repository.

To create `.contour/policy.toml`, `.contour/FORMATS.md` and the pull-request template, install the
Python package and run `contour init` in the repository. When the CLI is absent, the skill's fallback
copies `references/scaffold/policy.toml`, `FORMATS.md` and `pull_request_template.md` after the user
agrees; those are the same files `contour init` writes. It never writes them unasked.
