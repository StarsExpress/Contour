---
layout: page

hero:
  name: Contour
  text: Version Control Governance
  tagline: One file to govern commits, pull requests, merges, branches, and code review follow-ups. Read by agents, checked by CI.
  actions:
    - theme: brand
      text: Getting Started
      link: /getting-started
    - theme: alt
      text: Policy
      link: /policy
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

<HomeHero />

<VPHomeFeatures />

<div class="vp-doc home-body">

> [!IMPORTANT]
> **Contour is not a general gate.** The skill states the rules to an agent, and `contour check` lets a human or CI verify what Git records. Rules such as who may press Merge are not enforced by the checker. The only refusal inside the agent harness is the review push guard: where `contour hook push-guard` is wired as a harness hook, it denies a push past `prs.max_pushes_per_request` before the command runs. The other refusal is opt-in at the Git level: the `commit-msg` hook from `contour hook install` rejects a commit whose message breaks the policy. See [Hooks](./hooks).

## Start Here

- [Getting Started](./getting-started): the first run — `init`, edit the policy, `check`.
- [Install](./install): all three installs — Python package, DeepSeek Harness, Claude Code.
- [Stealth Mode](./stealth): a repository you do not own, with no tracked file.
- [CLI](./cli): every command, the exit codes, and the version notice.
- [Configure](./configure): the keys a repository sets most often.
- [Policy](./policy): every field, its default, and what it constrains.

Everything else is in the sidebar.

</div>
