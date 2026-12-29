# Workspace and archive

## Where an agent works

`work.mode` is `in-repo` (default, every write is tracked) or `detached`, where `contour work start`
unpacks the base commit into `work.dir`, `contour work apply --confirm` copies it back, and `contour
work discard` throws the copy away.

The shadow copy is unpacked from `HEAD` with no `.git`, so nothing in it is visible to Git until
`contour work apply --confirm`. `apply` never overwrites a file whose repository copy has moved since
the workspace started; it skips and reports it.

> [!CAUTION]
> `contour work apply --mirror` also **deletes untracked files** that the workspace does not carry, and **Git cannot restore them**. Git-ignored files and dot-named files are left alone, but the protection reads the file's own name: an untracked `.vscode/settings.json` sits inside a dot-named folder and **is** deleted. Run it without `--confirm` first to read the plan.

## Keeping an archive

`archive.enabled = true` mirrors `branch.default` into `archive.dir`. **`contour archive sync` clears
the directory and writes the branch over it**, so point `archive.dir` at a directory of its own. `contour archive sync --dry-run` reports what would change first.

`contour archive status` compares the copy with the branch and exits `1` on drift, which answers "is
the snapshot current?" without spending a sync.

A sync refuses to clear a filesystem root, the home directory or the repository, any directory
containing either, and anything inside the Git directory. It also refuses a non-empty directory
that has no `.contour-managed` marker, so point a new archive at an empty or missing directory.
