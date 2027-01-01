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
It also pins the full command and matcher of every event, so `Stop` and the write `PostToolUse` stay
addressed to `gate.py` and the three guard events to `push_guard.py`.

`PushGuardWrapperTest` covers `tools/gate/push_guard.py`: it is silent in another repository that
carries a policy, exits 0 through the wrapper on a missing, unknown or valueless `--event` and an
extra argument, and a prompt from outside this checkout resets a counted session through it. An
unset or blank `CONTOUR_PUSH_GUARD_STATE_DIR` lands on the package's per-user temp default — the
lesson of the 2026-12-31 sandbox trial. The wrapper itself no longer points the state anywhere:
the package's default is already where the sandbox can write, and a fallback of its own would split
this checkout's count from a `--push-guard dsh` bundle's.

`BlusherStopWrapperTest` covers `tools/blusher-hooks/stop.py`: a block reason gets the
`[contour-gate]` prefix, a warning, a clean stop and the exit code pass through, and a failed
rewrite still delivers the block as Blusher wrote it.

`GateDecisionTest` pins that a block reason from `gate.py` starts with the one constant
`contour.push_guard.GATE_PREFIX` that the guard also reads.

`GateDefinitionTest` is the one test about `scripts/check.py`: the mid-turn subset must remain a subset
of the full gate. If a step is added to one list and not the other, that test is what notices.
