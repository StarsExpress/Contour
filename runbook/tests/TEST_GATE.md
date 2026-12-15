# TEST_GATE — the Stop decision, its state and its JSON

Add tests here when: you change `tools/gate/gate.py`, the failures it recognizes, the block/warn/cap
rules, the state it keeps, or the `--fast` subset.

Two layers, tested separately:

- **Decision** — a throwaway checkout with a stub `scripts/check.py` driven by two files beside it, so
  a test can produce any output and any exit code without running the real pipeline. This is where
  clean, block, warn, cap and reset are pinned, and where the signature's indifference to line numbers
  is pinned.
- **Command line** — the real script as a subprocess, with the JSON the bridge sends on stdin. The
  assertion is the contract the host sees: exit code 0 in every case, one JSON object on stdout, and
  silence outside this checkout.

`HookWiringTest` pins the portable half of the wiring: the tracked `hooks.json` addresses the script
through `${CLAUDE_PROJECT_DIR}` and carries no absolute path, so only the generated patch is
machine-specific.

`GateDefinitionTest` is the one test about `scripts/check.py`: the mid-turn subset must remain a subset
of the full gate. If a step is added to one list and not the other, that test is what notices.
