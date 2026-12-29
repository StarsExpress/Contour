# Stealth Mode

Follow a project's conventions without adding a tracked file to it. From your clone:

```console
$ contour init --stealth
$ git status --porcelain
$
```

```text
.contour/
├── .gitignore     # "*": the folder ignores itself.
├── policy.toml    # The project's conventions, as you describe them.
└── FORMATS.md     # Worked examples.
```

No pull-request template, no skill copy, no `AGENTS.md` or `CLAUDE.md` block, and nothing under
`.git/`. The route is small — the two files `contour init` writes under `.contour/`,
plus a `.gitignore` that hides the folder, minus everything the project's own repository would have to carry.

## How to work it

1. **Install a plugin** ([Install](./install)). Stealth writes no pointer into the repository, so the
   globally installed skill is what tells your agent to read the policy.
2. **Match the project.** The starting policy holds Contour's defaults, not theirs. Ask your agent:
   "Edit `.contour/policy.toml` to match this project's `CONTRIBUTING.md`, pull-request template and
   recent history."
3. **Check your own work** with `contour check --current`. Their CI never sees your policy.

> [!IMPORTANT]
> - Stealth keeps Contour's files out of the project.
> - **It doesn't replace the project's disclosure rules for AI help.** Follow them.

## Good to know

| Situation | What happens |
|---|---|
| New clone or `git worktree` | Starts without `.contour/`: run `init --stealth` again, or copy the folder |
| `git clean -x` | Deletes `.contour/`, your edits included |
| `git add -f` | Still stages the files |
| Project already tracks `.contour/` | Nothing can be hidden; the command says `NOT hidden` |
| `.contour/.gitignore` already exists | It is kept; if it does not contain `*`, the command says `NOT hidden` |
