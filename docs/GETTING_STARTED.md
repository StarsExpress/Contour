# Getting Started

Contour governs how a repository wants commits, branches, pull requests and merges done. The rules
live in one TOML file that humans, agents and CI all read. [Install](./install) covers all three
installs; the quickest start is the package, which needs Python 3.11 or later:

```bash
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

## Init

From the repository root:

```bash
contour init
```

`init` writes `.contour/policy.toml` (the conventions) and `.contour/FORMATS.md` (worked examples),
a pull-request template, the repository skill copies, and a pointer block in `AGENTS.md` and
`CLAUDE.md`.

## Edit the policy

Open `.contour/policy.toml` and match it to how the repository actually works: which branch is the
trunk, whether side branches are short- or long-lived, how a change lands.

> [!NOTE]
> - **Every key is optional.** A key you leave out takes its documented default.
> - The keys a repository sets most often are on the [Configure](./configure) page, and every field is listed in the [Policy reference](./policy-reference).

## Check

```bash
contour check
```

That validates the policy file itself. To judge the current branch and its newest commit:

```bash
contour check --current
```

On a branch that follows `branch.naming` with a commit whose body carries the required sections, the
report is:

```text
checked 1 commit(s)
no violations
```

Every command, the exit codes, `--strict` and the CI setup live on the [CLI](./cli) page; how a
change lands is on [Landing and CI](./landing-and-ci).
