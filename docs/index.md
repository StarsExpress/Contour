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
    details: Every stage of a change lives in the same .contour/policy.toml. Branches, commits, pull requests, merges, and sync rules are declared together so they cannot disagree.
  - title: Three Readers, One File
    details: A human before opening a pull request, contour check in CI, and the contour skill before an agent's first commit read the same TOML.
  - title: Agent-Aware
    details: Govern whether an agent may co-author, address review findings, or press merge. The skill states the rules before the agent acts.
  - title: Stealth Mode
    details: Follow a project's conventions without adding a tracked file. contour init --stealth keeps your policy local.
---

## Quick Start

Install Contour as a Python package:

```bash
uv tool install "contour @ git+https://github.com/StarsExpress/Contour@v1.5.0"
```

Initialize a repository:

```bash
contour init
```

Check your policy and current branch:

```bash
contour check --current --strict
```

Read the [Getting Started guide](./getting-started) for a full walkthrough.
