---
layout: home

hero:
  name: Contour
  text: Version Control Governance
  tagline: One file to govern commits, pull requests, merges, branches, and code review follow-ups. Read by agents, checked by CI.
  actions:
    - theme: brand
      text: Getting Started
      link: /getting-started
    - theme: alt
      text: Policy Reference
      link: /policy-reference
    - theme: alt
      text: GitHub
      link: https://github.com/StarsExpress/Contour

features:
  - title: One Policy File
    details: Every stage of a change lives in the same .contour/policy.toml. Rules are declared together so they align.
  - title: Three Readers, One File
    details: A human before opening a pull request, contour check in CI, and the contour skill before an agent's first commit read the same TOML.
  - title: Agent-Aware
    details: Govern whether an agent may co-author, address review findings, or press merge. The skill states the rules before the agent acts.
  - title: Stealth Mode
    details: Follow a repo's conventions without adding a tracked file. contour init --stealth keeps your policy local.
---

> [!IMPORTANT]
> **Contour is not a gate.** The skill states the rules to an agent, and `contour check` lets a human or CI verify what Git records. Rules such as who may press Merge or how many review pushes an agent may make are not enforced by the checker.

## Start Here

- [Getting Started](./getting-started): the first run — `init`, edit the policy, `check`.
- [Install](./install): all three installs — Python package, DeepSeek Harness, Claude Code.
- [Stealth Mode](./stealth): a repository you do not own, with no tracked file.
- [CLI](./cli): every command, the exit codes, and the version notice.
- [Landing and CI](./landing-and-ci): how a change lands, and the CI example.
- [Workspace and Archive](./workspace-and-archive): detached edits and a plain copy of the trunk.
- [Upgrading](./upgrading): moving from 1.4.0.
- [Configure](./configure): the keys a repository sets most often.
- [Advanced Configuration](./advanced-configuration): the other keys, by what you are deciding.
- [Policy Reference](./policy-reference): every field, its default, and what it constrains.
