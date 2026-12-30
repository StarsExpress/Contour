import { h } from 'vue'
import { withBase } from 'vitepress'
import DefaultTheme, { VPHomeHero, VPHomeFeatures } from 'vitepress/theme'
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

// The home page uses layout: page so the sidebar shows without the article column
// of layout: doc, which squeezed the hero and underlined its buttons; the hero and
// the feature cards return as components. The hero carries its image column here,
// because a markdown component cannot receive the layout slot a VPHome page would pass.
const HomeHero = () => h(VPHomeHero, null, { 'home-hero-image': heroImage })

export default {
  extends: DefaultTheme,
  // Layout.vue provides hero-image-slot-exists from this slot's presence, which is
  // what lets VPHero render its image column; no page uses layout: home anymore, so
  // the slot itself never renders and only the flag matters.
  Layout: () => h(DefaultTheme.Layout, null, { 'home-hero-image': heroImage }),
  enhanceApp: (ctx) => {
    // No explicit DefaultTheme.enhanceApp call: the client runs the base theme's
    // enhanceApp before this one, and calling it again registers Badge twice.
    ctx.app.component('HomeHero', HomeHero)
    ctx.app.component('VPHomeFeatures', VPHomeFeatures)
  },
}
