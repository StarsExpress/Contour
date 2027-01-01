# TEST_SURFACES — the hook, plugin, skill copies, bundle, version notice and the basic exit codes

Add tests here when: you change the commit-msg hook, the push guard's installer and its wiring, `contour hook doctor`, the Claude manifest, skill sync, the skill's version line, the notice `contour check` prints, the bundle smoke test, the install pins in `README.md` and `docs/`, or the basic exit-code contract.

These are the surfaces around the product: the opt-in hook, the plugin manifests, the generated skill copies, the bundle registration, the skill version notice and the basic exit-code contract: 2 for a check that cannot run, 1 for a violation. The notice tests pin the one stderr line `check` prints at the start of every run whose arguments parse — the skill version it expects — and assert that no exit code and no stdout byte moves with it, `--json` included. A test that needs a repository builds one in a temporary directory; nothing here reads this checkout's own history.

The install pin test reads `README.md` and `docs/*.md` from this checkout, and fails on a pin that is not
`__version__` or when it finds no pin at all.

The push guard install tests pin what `contour hook install --push-guard` writes: the DSH bundle
(`hooks.json`, `package.json` with the bridge pin, generated `cordis.patch.yml`, a `.gitignore` of
`*`), every wired command ending in `|| exit 0` and naming no path, the `bash|Bash` matcher on the
two tool rows and none on `UserPromptSubmit`, a second DSH run rewriting the generated patch (a
moved repository is repaired on reinstall), the
Claude Code merge keeping every existing key and hook and adding nothing on a second run, an
unparsable or non-object settings file refused with nothing written, bare `hook install` untouched,
an unknown harness refused by the parser, and the install naming a missing policy without writing
one. The doctor tests pin its exit code without a policy and its report lines.
