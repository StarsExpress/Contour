# Upgrading

::: warning Deprecated name
- `prs.single_attempted_address_max_steps` is renamed to `prs.max_pushes_per_request`, and will be removed in
v2.0.0.
- The limit's default is `1`, down from `5`, and the value is now read as pushes rather than fixes.
- `CHANGELOG.md` states the exact behavior while both names exist.
:::

## From 1.4.0

Change the CLI pin and the key in the same pull request.

1. **Upgrade every CLI, not only CI's.** 1.4.0 and older reject `prs.max_pushes_per_request` and exit 2, so update local installs and the machines that run the commit-msg hook too.
2. **Decide the limit.** A policy that `init` wrote with 1.3.0 through 1.4.0 has the old key at `5`.
   - To keep `5`, rename the key to `prs.max_pushes_per_request` and keep the number.
   - To take the new default of `1`, delete the line.
3. **Expect a note until you do.** The old key still works and is reported as a note, which `--strict` does not fail on. So the upgrade pull request passes even though CI judges it by the base commit's policy, which still has the old key.

See [Stability](https://github.com/StarsExpress/Contour#stability) for what each release may and may not change.
