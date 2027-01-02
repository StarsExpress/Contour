# Configure

Settings live in `.contour/policy.toml` at the repository root. Every key is optional, an unknown key is
an error, and `contour show` prints the merged result. The keys a repository sets most often:

| Key | Default | Meaning |
|---|---|---|
| `branch.default` | `main` | The trunk branch name; never assume it. |
| `branch.side` | `short-lived` | `short-lived` (one branch per change), `long-lived`, or `none` (trunk-only). |
| `branch.long_lived` | `[]` | The long-lived branches agents work on; required with `side = "long-lived"`. |
| `commits.agent_coauthor` | `allow` | `allow` (only emails in `commits.agents`; **anyone while that list is empty**, with a note), `require` (one of them) or `forbid` (none). |
| `prs.body_sections` | `["why", "what", "verification", "risk"]` | Headings for the pull-request template, **and the sections `check` requires** of a pull request and a squash body. |
| `merges.method` | `merge` | `merge`, `squash` or `rebase`. |
| `merges.agent_may_merge` | `"never"` | `never`, `on_request` (only the pull request the user names), or `always`. |
| `prs.max_pushes_per_request` | `1` | After the pull request is open, every push that brings new commits of the branch's own counts, whether or not it answers a review. **The push that opens pull request doesn't count.** |
| `prs.agent_may_address_review` | `"on_request"` | `never` reports review findings only; `on_request` stops after reporting and changes only what the user names; `always` addresses findings from this repository's review workflow and from people with write access, and only reports the rest. |

::: warning Deprecated name
- `prs.single_attempted_address_max_steps` is renamed to `prs.max_pushes_per_request`, and will be removed in v2.0.0.
- The limit's default is `1`, down from `5`, and the value now counts pushes rather than fixes.
- `CHANGELOG.md` states the exact behavior while both names exist. See [Upgrading](./upgrading).
:::

> [!IMPORTANT]
> - **A squash policy with long-lived branches needs `sync.after_merge = "reset"`**, because a squash rules out a fast-forward. `contour init --method squash --side long-lived --long-lived dev` writes it for a new policy; in an existing `policy.toml`, set it yourself.
> - `prs.max_pushes_per_request`, `prs.agent_may_address_review` and `merges.agent_may_merge` are rules the skill gives the agent. `check` cannot enforce them, but where `contour hook push-guard` is wired as a harness hook it denies a push past `prs.max_pushes_per_request` before the command runs; see [Hooks](./hooks).
> - An agent signs as its own model, never as the harness or another model, and stops when a required or restricted signature has no listed address for it. The skill gives this rule; `check` reads only the email, so it cannot enforce it.

> [!WARNING]
> This callout box is related to your token budget. Read carefully 😉😏
>
> `prs.agent_may_address_review` and `prs.max_pushes_per_request` together control:
> - May an agent address code review findings without being asked? Only under `"always"`.
> - How many pushes of the branch's own new commits may one user request spend, review answers or not? The default is set to `1` for a reason. Please think twice before raising this number.


Remaining keys are on [Advanced Configuration](./advanced-configuration) page.

The full field list, with every default, is on [Policy](./policy) page. The
same defaults as a copyable file ship as `references/policy.toml`.

Common init variants:
- `contour init --side long-lived --long-lived dev`.
- `contour init --method squash`.
- `contour init --method squash --side long-lived --long-lived dev` (also sets `sync.after_merge = "reset"`).
- `contour init --direct`.

These apply when `init` first writes the policy. An existing `policy.toml` is kept, so edit the file instead; `--force` rewrites it and loses your edits.
