#!/usr/bin/env node
/**
 * Smoke-test the bundle without a Harness session: register the provider with a
 * stub context, then read the skill the way the registry would and compare it
 * with the canonical source. Run: node scripts/check_plugin.mjs
 */

import { readFile } from 'node:fs/promises'

import { apply, inject, name } from '../plugin/lib/index.js'

let provider
const context = { skills: { registerProvider: (factory) => { provider = factory() } } }
apply(context)

if (!provider) throw new Error('apply() did not register a provider')
if (provider.name !== 'contour') throw new Error(`provider name is ${provider.name}`)

const candidates = await provider.list()
if (candidates.length !== 1) throw new Error(`expected one candidate, got ${candidates.length}`)
const [candidate] = candidates
if (candidate.name !== 'contour') throw new Error(`skill name is ${candidate.name}`)
if (!candidate.description) throw new Error('skill has no description')
if (!candidate.resourceBase?.path?.endsWith('/skill/contour/')) {
  throw new Error(`resource base does not point at the skill directory: ${candidate.resourceBase?.path}`)
}

const definition = await provider.get(candidate)
const canonical = await readFile(new URL('../skills/contour/SKILL.md', import.meta.url), 'utf8')
if (definition.content !== canonical) throw new Error('bundle copy differs from skills/contour/SKILL.md')

// The bundled provider supplies the description itself, so it must not drift
// from the frontmatter a repository copy is discovered by.
const frontmatter = canonical.match(/^---\n([\s\S]*?)\n---\n/)?.[1]
if (!frontmatter) throw new Error('SKILL.md has no frontmatter')
const declared = frontmatter
  .split('\n')
  .find((line) => line.startsWith('description:'))
  ?.slice('description:'.length)
  .trim()
if (declared !== candidate.description) {
  throw new Error(`description drifted from SKILL.md frontmatter:\n  bundle:     ${candidate.description}\n  frontmatter: ${declared}`)
}

const references = await readFile(new URL('../skills/contour/references/POLICY.md', import.meta.url), 'utf8')
if (!references.includes('short-lived') || !references.includes('`[branch]`')) {
  throw new Error('unexpected reference content')
}

console.log(
  JSON.stringify({ plugin: name, inject, skill: candidate.name, rank: candidate.rank, bytes: definition.content.length })
)
