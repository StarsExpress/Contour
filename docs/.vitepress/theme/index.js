import { h } from 'vue'
import { withBase } from 'vitepress'
import DefaultTheme from 'vitepress/theme'
import './platforms.css'

const icons = '/platforms/'

const platform = (label, anchor, images) =>
  h('a', { href: withBase(`/install.html#${anchor}`) }, [
    ...images.map(([file, mode]) => h('img', { src: withBase(icons + file), class: mode, alt: '' })),
    h('span', label),
  ])

// The logo with the three installs directly under it, in the hero's image column.
const heroImage = () =>
  h('div', { class: 'hero-brand' }, [
    h('img', { class: 'hero-logo', src: withBase('/logo.png'), alt: 'Contour logo' }),
    h('div', { class: 'platforms' }, [
      platform('DeepSeek Harness', 'deepseek-harness-plugin', [['deepseek_logo.svg']]),
      platform('Claude Code', 'claude-code-plugin', [['claude_logo.svg']]),
      platform('Python Package', 'python-package', [
        ['python_logo.svg', 'light-only'],
        ['python_logo_dark.svg', 'dark-only'],
      ]),
    ]),
  ])

export default {
  extends: DefaultTheme,
  Layout: () => h(DefaultTheme.Layout, null, { 'home-hero-image': heroImage }),
}
