# Contour runbook

> **Load when:** you are starting any task in this repository; this file says which other file to read.

Task-scoped knowledge, read on demand, in the style the agent skills use: every page opens with the
situation that makes it worth loading, holds one topic, and is short enough to read in full. The name
is the operations one. A runbook is the written procedure someone follows for a given situation; here
the reader is usually an agent, and the situation is the task in front of it.

Nothing here restates the code. Where a page and the code disagree, the code wins and the page is
wrong. `AGENTS.md` at the repository root is the entry point: it sends you to `INVARIANTS.md` first,
then back here to pick the page for the task.

## Read This First, By Task

| If you are about to... | Read |
|---|---|
| Start any task, or check what "done" means | [INVARIANTS.md](INVARIANTS.md), "Working Rules" |
| Change something a rule depends on | [INVARIANTS.md](INVARIANTS.md), "The Rules That Must Stay True" |
| Understand how the pieces fit before editing `src/contour/` or `scripts/` | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Add or change a test, or decide which test file to extend | [tests/INDEX.md](tests/INDEX.md), then the matching page |
| Run, install, pack or wire the checks and hooks | [COMMANDS.md](COMMANDS.md) |
| Change behavior a user sees, or edit the documentation site in `docs/` | [ARCHITECTURE.md](ARCHITECTURE.md), "The Documentation Site" |
| Ask "why is it like this?" before changing it | [DECISIONS.md](DECISIONS.md) |
| Do the next piece of decided work | the one file in `next_steps/` the owner names |
| (never act on these) | `discussions/`: one file per open topic, context only |

## The Two Phases

Work moves in one direction, and a plan file exists only while its work does.

```text
discussions/<TOPIC>.md   ->   next_steps/<TOPIC>.md   ->   code + tests + runbook   ->   delete the plan
     talk it through            the owner names it          the change lands              the owner confirms
```

- **Discuss first.** A `discussions/` file is one open topic: what is being weighed, what each option
  costs, what the session leans toward and why. Nothing there is decided, so **never act on it**.
- **Decide, then move the file.** When the owner decides, the same file moves into `next_steps/` with
  `mv`, keeping its name. The decision it records is now the work order.
- **Execute only what is named.** Work on the file in `next_steps/` the owner names, and nothing else.
  A session that finds two plausible plan files asks; it does not pick.
- **Delete after the owner confirms.** When the owner says the work is done, delete the plan file in
  that same turn. Do not archive it, do not mark it done, do not leave a summary behind: a plan that
  survives its work is a lie about what is next.
- **Keep the plan current.** If a decision replaces earlier text, rewrite or delete that text in
  place. Revision notes stacked on top of old text are how a plan file stops being true.
- One file per item, no numbering, no implied order; priority changes at any time.

Every file in both folders opens the same way, so the folder can be skimmed with `head -n 3`:

```text
line 1: # Title
line 2: (blank)
line 3: one-line summary: what it is and where it stands
```

`tests/test_runbook.py` fails the gate when a file in either folder breaks that shape.

## What Is In This Folder

| File | What it holds |
|---|---|
| `README.md` | this map, and the two-phase rule |
| `INVARIANTS.md` | working rules every task follows, then the rules that must stay true and what enforces each |
| `ARCHITECTURE.md` | the shape of the system and its diagrams: boundaries, the policy pipeline, the gate |
| `DECISIONS.md` | what was decided and why, including what looks wrong and is intentional |
| `COMMANDS.md` | every command worth running, with the reason it is the one to run |
| `tests/INDEX.md` | which test file a change belongs to |
| `discussions/`, `next_steps/` | the two phases, one file per item |

## Keeping This Folder Healthy

- **A new test script ships with its page and its `INDEX.md` row, in the same change.** The gate fails
  otherwise, because `tests/test_runbook.py` runs inside it.
- **A new must-not-break rule** gets a row in `INVARIANTS.md` and a sentence saying what enforces it.
  A rule with no enforcement says "none, by design" and why, rather than leaving the cell blank.
- **A decision** goes into `DECISIONS.md` with its reason; how the thing works goes into
  `ARCHITECTURE.md`.
- **A behavior change** updates the `ARCHITECTURE.md` paragraph that describes it and the `docs/` page
  its users read, in the same change. `docs/` is for people who use Contour; this folder is for those
  who develop it.
  A diagram that disagrees with the text is fixed with the text.
- **`AGENTS.md` stays short.** Anything needed for only one kind of task belongs here instead.
