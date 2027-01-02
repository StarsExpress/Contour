# Upgrading

::: warning Deprecated name
- `prs.single_attempted_address_max_steps` is renamed to `prs.max_pushes_per_request`, and will be removed in
v2.0.0.
- The limit's default is `1`, down from `5`, and the value is now read as pushes rather than fixes.
- `CHANGELOG.md` states the exact behavior while both names exist.
:::

## From 1.5.0

1.6.0 adds the review push guard, and the guard is opt-in: nothing refuses until a harness runs the
hook, and `contour check` enforces no push limit. The release also changes two skill rules that
every session feels, hook wired or not — the `Co-authored-by:` rules and the push count — so this
page covers those too.

1. **Upgrade the CLI first.** 1.5.0 has neither `contour hook push-guard` nor the `--push-guard`
   option. The wired commands end in `|| exit 0`, so an old CLI leaves the guard silent rather than
   blocking — silent is the danger, so upgrade the CLI the harness runs before wiring anything.
2. **Put every model's own address in `commits.agents`.** 1.6.0's skill no longer lets a model
   borrow another model's signature: where the policy permits or requires a `Co-authored-by:`
   trailer and the working model's address is missing from a non-empty `commits.agents`, the agent
   stops. Add the addresses in this upgrade, and land them on the base branch first — CI reads the
   base policy and keeps reporting work signed with an address the base lacks until it has it.
3. **Refresh the skill copies and the pins.** Both changed rules live in the skill, and the two
   kinds of install are carried separately. A repository that keeps its own copy runs
   `contour init --only-skill --force`, which rewrites the skill copies it already has — the
   `.agents/skills/contour/` and `.claude/skills/contour/` folders — and touches nothing else. A
   skill installed as a plugin has no repository copy for that command to reach: its pin is moved
   by hand. A repository copy can take precedence over a plugin's skill, so moving only the pin may
   leave the old rules loaded.
4. **Know the new push count, which moved both ways.** 1.5.0 counted the pushes made to answer a
   review. 1.6.0 counts every push after the pull request is open that brings new commits of the
   branch's own, whether or not it answers a review, so some pushes that counted are now free and
   some that were free now count. Any next message from you, a question included, resets the count.
   The key's name and its default of `1` are unchanged, and README "Stability" records this
   redefinition as an owner-approved exception.
5. **The guard itself needs no policy change.** 1.5.0 already knows `prs.max_pushes_per_request`,
   and the guard reads that same key; nothing is added or renamed for it to work. Step 2's
   `commits.agents` edit serves the signature rule, not the guard.
6. **Wire only where you want the refusal, and mind its reach.** The reach differs by harness:
   `contour hook install --push-guard claude-code` merges the three rows into that checkout's
   `.claude/settings.json`, so the refusal holds in that checkout's sessions alone and another
   checkout needs its own install — unless that file is committed, because then every clone and
   worktree holding the commit carries the rows; `--push-guard dsh` writes a bundle under
   `~/.config/contour/push-guard/` and prints the `dsh plugin --profile <name> add …` command to
   run rather than running it — once added, the bundle guards every checkout with a policy under
   that profile, not only the one installed from. The DSH bundle pins the hook bridge at
   `0.3.0-rc.1` and needs a DSH that matches it: a mismatched bridge mounts nothing and says
   nothing.
7. **Check it from inside a harness session.** `contour hook doctor` says whether the guard can work
   where it runs — exit 0 ready, 1 not ready, 2 could not run. [Hooks](./hooks) has the wiring, the
   refusal and its known limits.

## From 1.4.0

Change the CLI pin and the key in the same pull request.

1. **Upgrade every CLI, not only CI's.** 1.4.0 and older reject `prs.max_pushes_per_request` and exit 2, so update local installs and the machines that run the commit-msg hook too.
2. **Decide the limit.** A policy that `init` wrote with 1.3.0 through 1.4.0 has the old key at `5`.
   - To keep `5`, rename the key to `prs.max_pushes_per_request` and keep the number.
   - To take the new default of `1`, delete the line.
3. **Expect a note until you do.** The old key still works and is reported as a note, which `--strict` does not fail on. So the upgrade pull request passes even though CI judges it by the base commit's policy, which still has the old key.

See [Stability](https://github.com/StarsExpress/Contour#stability) for what each release may and may not change.
