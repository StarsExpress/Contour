# Contour for DeepSeek Harness

This bundle registers the `contour` skill globally. It installs neither the CLI nor any file in a
repository.

To create `.contour/policy.toml`, `.contour/FORMATS.md` and the pull-request template, install the
Python package and run `contour init` in the repository. When the CLI is absent, the skill's fallback
copies `references/policy.toml` and `references/FORMATS.md` after the user agrees; it never writes
those files unasked.
