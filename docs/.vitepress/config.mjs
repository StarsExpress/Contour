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
  themeConfig: {
    nav: [
      { text: 'Getting Started', link: '/getting-started' },
      { text: 'Policy Reference', link: '/policy-reference' },
    ],
    sidebar: [
      {
        text: 'Guide',
        items: [
          { text: 'Getting Started', link: '/getting-started' },
          { text: 'Install', link: '/install' },
          { text: 'Stealth Mode', link: '/stealth' },
        ],
      },
      {
        text: 'Using the CLI',
        items: [
          { text: 'CLI', link: '/cli' },
          { text: 'Landing and CI', link: '/landing-and-ci' },
          { text: 'Workspace and Archive', link: '/workspace-and-archive' },
          { text: 'Upgrading', link: '/upgrading' },
        ],
      },
      {
        text: 'Configuration',
        items: [
          { text: 'Configure', link: '/configure' },
          { text: 'Advanced Configuration', link: '/advanced-configuration' },
        ],
      },
      {
        text: 'Reference',
        items: [
          { text: 'Policy Reference', link: '/policy-reference' },
        ],
      },
    ],
    socialLinks: [
      { icon: 'github', link: 'https://github.com/StarsExpress/Contour' },
    ],
    editLink: {
      pattern: 'https://github.com/StarsExpress/Contour/edit/main/docs/:path',
    },
    footer: {
      message: 'Released under the MIT License.',
    },
  },
})
