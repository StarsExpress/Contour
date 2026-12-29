# Landing and CI

## How a change lands

Two switches in `[commits]` decide which paths may put a change on the trunk:

| `allow_direct_to_default` | `allow_pr_to_default` | Who may land |
|---|---|---|
| `false` (default) | `true` (default) | Pull requests only: a side branch must exist |
| `true` | `true` | Both direct commits and pull requests |
| `true` | `false` | Direct commits only: a trunk-only repository |
| `false` | `false` | Neither, which `contour check` rejects as an error |

GitHub's button and `gh pr merge` without `--subject` use GitHub's own wording by default; to control
the message, use `gh pr merge --subject --body`. `check --message --as merge` applies the subject
limit and the language rule, and does not count a squash's trailing ` (#<n>)`.

`contour init --direct` flips only `allow_direct_to_default`; the side and pull-request settings stay
as given. It applies when `init` first writes the policy: an existing `policy.toml` is kept, so set the key in the file instead.

## In CI

A pull-request job can judge only what the pull request adds, and read the policy from the base commit
so the branch cannot relax the rule it is judged by:

```yaml
name: Contour
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]  # `edited` re-checks a changed title or body.
jobs:
  contour:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
      - run: |
          printf '%s\n\n%s\n' "$PR_TITLE" "$PR_BODY" > pr.txt
          contour check --policy-ref "$BASE_SHA" --commit "$BASE_SHA..$HEAD_SHA" --strict
          contour check --policy-ref "$BASE_SHA" --branch "$HEAD_REF" --strict
          contour check --policy-ref "$BASE_SHA" --message pr.txt --as pr --strict
        env:
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
          HEAD_REF: ${{ github.head_ref }}
          PR_TITLE: ${{ github.event.pull_request.title }}
          PR_BODY: ${{ github.event.pull_request.body }}
```

`--policy-ref "$BASE_SHA"` reads the policy from the base commit, and the title and body arrive through
`env` rather than a `run:` line because a pull-request title is attacker-controlled text. On the pull
request that first adds the policy, the base has none, so `--policy-ref` judges by the working tree's
copy and warns.

In CI, fetch the full history (`fetch-depth: 0` in GitHub Actions); with a shallow clone the base is
missing and the command exits 2.
