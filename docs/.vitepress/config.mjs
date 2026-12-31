import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'Contour',
  description: 'Version control governance for agents and humans',
  base: '/Contour/',
  lang: 'en-US',
  // Sources are named like GETTING_STARTED.md; the published address stays getting-started.html.
  // GitHub Pages serves files as-is, so addresses keep the .html suffix.
  rewrites: (id) => id.toLowerCase().replaceAll('_', '-'),
  lastUpdated: true,
  // head links do not get base prepended, so the path carries /Contour/.
  head: [['link', { rel: 'icon', type: 'image/png', href: '/Contour/favicon.png' }]],
  themeConfig: {
    nav: [
      { text: 'Getting Started', link: '/getting-started' },
      { text: 'Policy', link: '/policy' },
      { text: 'Changelog', link: '/changelog' },
    ],
    sidebar: [
      {
        text: 'Guide',
        collapsed: false,
        items: [
          { text: 'Getting Started', link: '/getting-started' },
          { text: 'Install', link: '/install' },
          { text: 'Stealth Mode', link: '/stealth' },
          { text: 'Hooks', link: '/hooks' },
        ],
      },
      {
        text: 'Using the CLI',
        collapsed: false,
        items: [
          { text: 'CLI', link: '/cli' },
          { text: 'Landing and CI', link: '/landing-and-ci' },
          { text: 'Workspace and Archive', link: '/workspace-and-archive' },
          { text: 'Upgrading', link: '/upgrading' },
        ],
      },
      {
        text: 'Configuration',
        collapsed: false,
        items: [
          { text: 'Configure', link: '/configure' },
          { text: 'Advanced Configuration', link: '/advanced-configuration' },
        ],
      },
      {
        text: 'Reference',
        collapsed: false,
        items: [
          { text: 'Policy', link: '/policy' },
          { text: 'Changelog', link: '/changelog' },
        ],
      },
    ],
    socialLinks: [
      { icon: 'github', link: 'https://github.com/StarsExpress/Contour' },
    ],
    footer: {
      message: 'Released under the MIT License.',
    },
  },
})
