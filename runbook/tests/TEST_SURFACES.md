# TEST_SURFACES — the hook, plugin, skill copies, bundle and the basic exit codes

Add tests here when: you change the commit-msg hook, the Claude manifest, skill sync, the bundle smoke test or the basic exit-code contract.

These are the surfaces around the product: the opt-in hook, the plugin manifests, the generated skill copies, the bundle registration and the basic exit-code contract: 2 for a check that cannot run, 1 for a violation. A test that needs a repository builds one in a temporary directory; nothing here reads this checkout's own history.
