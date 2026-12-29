# TEST_SURFACES — the hook, plugin, skill copies, bundle, version notice and the basic exit codes

Add tests here when: you change the commit-msg hook, the Claude manifest, skill sync, the skill's version line, the notice `contour check` prints, the bundle smoke test, the install pins in `README.md` and `docs/`, or the basic exit-code contract.

These are the surfaces around the product: the opt-in hook, the plugin manifests, the generated skill copies, the bundle registration, the skill version notice and the basic exit-code contract: 2 for a check that cannot run, 1 for a violation. The notice tests pin the one stderr line `check` prints at the start of every run whose arguments parse — the skill version it expects — and assert that no exit code and no stdout byte moves with it, `--json` included. A test that needs a repository builds one in a temporary directory; nothing here reads this checkout's own history.

The install pin test reads `README.md` and `docs/*.md` from this checkout, and fails on a pin that is not
`__version__` or when it finds no pin at all.
