# Worked examples

The shapes below are what `contour check` accepts with the default policy. Replace the wording, not the
structure, unless the policy says otherwise. A repository that keeps `.contour/FORMATS.md` has its own
examples, and those win over this file.

## Commit, English (default)

```
feat(contour): validate commit messages against the repository policy

Why: agents were inventing their own commit style per session, so history
read differently depending on who wrote it.

Verification: python3 -m pytest tests/test_checks.py -q -> 14 passed.
contour check --commit HEAD -> no violations.

Risk: none; the checker only reads history.
```

The subject is imperative and carries no trailing period. `Why` explains the problem, not the patch; the
diff already states what changed. `Verification` names the command and its outcome, so a reader can
decide whether to trust the commit without re-running it.

## Commit, 繁體中文

```
fix(sync): 修正長命分支同步時重複套用 rebase 的問題

Why: 分支在 before_pr 已同步過一次，第二次同步把同一個 upstream 變更
重新套用，產生重複的 commit。

Verification: 在 scratch repo 上重現，修正後 diff 與預期一致；
pytest tests/test_sync.py 全數通過。

Risk: 只影響 sync 路徑，rollback 為還原此 commit。
```

Type、scope 與行文格式維持英文慣例；`Why`／`Verification` 標籤保持英文，方便工具辨識，內容用專案語言。這就是 `language = "mixed"` 的實際樣子。

## Merge commit

```
Merge branch 'feat/contour-check' into main

What: add `contour check`, which validates policy files, branch names and
commit messages against `.contour/policy.toml`.

Why now: the branch has been green since the last sync, and every other
change is waiting on the policy file landing.
```

A merge commit answers one question the branch history cannot: why this branch, now. Do not summarize the
commits — they are already there.

For `method = "squash"` the same content becomes the single commit that lands, with the subject from the
pull-request title.

## Pull request

Title:

```
feat(contour): validate commit messages against the repository policy
```

Body:

```
### Why
Agents were inventing their own commit style per session, so history read
differently depending on who wrote it. The repository had conventions but no
place to state them that both humans and agents read.

### What
- Add `.contour/policy.toml` as the single source of truth for VCS conventions
- Add `contour check` so CI and agents validate against the same rules
- Ship a `contour` skill that loads the policy before the first commit

### Verification
- `python3 -m pytest -q` -> 21 passed
- `contour check --strict` on this branch -> no violations
- Manually confirmed a branch named `Feature/Thing` is rejected

### Risk
Policy files are new, so no repository changes behaviour until it adds one.
Rollback is reverting the commit; the CLI has no runtime side effects.
```

`Title` is the pull-request title, and `Body` starts at its first section heading. `contour check
--message <file> --as pr` still reads one file: the title on line 1, a blank line, then the body. `What`
is intent, not inventory. If a bullet would be obvious from the diff, drop it.

## Branch names

```
feat/contour-check
fix/sync-rebase-duplicate
chore/upgrade-pytest
```

Lowercase, hyphenated, at most five words. A ticket identifier belongs with the slug
(`feat/ABC-123-contour-check`), never alone — the branch is read months later by someone who does not
know the tracker.
