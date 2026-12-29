import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'Contour',
  description: 'Version control governance for agents and humans',
  base: '/Contour/',
  lang: 'en-US',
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
