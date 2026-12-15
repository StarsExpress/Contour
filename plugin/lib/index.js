/**
 * Contour bundle: contributes the `contour` skill to every session so a
 * repository only has to carry its own `.contour/policy.toml`.
 *
 * The skill body is the same file the Python package writes into
 * `.agents/skills/contour`; `scripts/sync_skill.py` keeps both copies identical.
 *
 * @module @contour/dsh-plugin-contour
 */

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const PROVIDER_NAME = 'contour'
/** `BUNDLED_SKILL_RANK` from `@deepseek-ai/dsh-skill`; below the project roots so a repo copy wins. */
const BUNDLED_SKILL_RANK = 600
const SKILL_BODY_URL = new URL('../assets/skill/contour/SKILL.md', import.meta.url)
const RESOURCE_BASE = {
  kind: 'directory',
  path: fileURLToPath(new URL('../assets/skill/contour/', import.meta.url)),
}
const INVOCATION = { modelInvocable: true, userInvocable: true }
const DESCRIPTION = "Follow this repository's version-control conventions for commits, branches, pull requests and merges, declared in .contour/policy.toml. Use before the first commit of a session, before pushing, before opening or merging a pull request, and whenever the user asks how this project wants changes submitted."

const CANDIDATE = {
  name: 'contour',
  description: DESCRIPTION,
  invocation: INVOCATION,
  provider: PROVIDER_NAME,
  source: 'bundled',
  resourceBase: RESOURCE_BASE,
  rank: BUNDLED_SKILL_RANK,
  locator: SKILL_BODY_URL,
}

const provider = {
  name: PROVIDER_NAME,
  list: () => Promise.resolve([CANDIDATE]),
  async get() {
    return {
      name: CANDIDATE.name,
      description: CANDIDATE.description,
      invocation: CANDIDATE.invocation,
      provider: CANDIDATE.provider,
      source: CANDIDATE.source,
      resourceBase: RESOURCE_BASE,
      content: await readFile(SKILL_BODY_URL, 'utf8'),
    }
  },
}

/** Cordis plugin name. */
export const name = 'skill-contour'
/** Service required by the provider. */
export const inject = ['skills']

/** Register the bundled `contour` skill provider on `ctx.skills`. */
export function apply(ctx) {
  ctx.skills.registerProvider(() => provider)
}
