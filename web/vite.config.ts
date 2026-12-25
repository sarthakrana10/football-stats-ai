import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

/** Asks for the main page's script, styles and Examples at once, not one after the other. A script does it because /admin gets the same HTML and needs none of them. */
const preload: Plugin = {
  name: 'preload',
  transformIndexHtml: {
    order: 'post',
    handler(_html, { bundle }) {
      const app = Object.values(bundle ?? {}).find((file) => file.type === 'chunk' && file.name === 'App')
      if (app?.type !== 'chunk') return
      const links = [
        { rel: 'modulepreload', href: `/${app.fileName}` },
        ...[...(app.viteMetadata?.importedCss ?? [])].map((file) => ({ rel: 'preload', as: 'style', href: `/${file}` })),
        { rel: 'preload', as: 'fetch', href: '/api/examples' },
      ]
      const add = `if (!location.pathname.startsWith('/admin')) for (const link of ${JSON.stringify(links)}) document.head.append(Object.assign(document.createElement('link'), { crossOrigin: '' }, link))`
      return [{ tag: 'script', children: add, injectTo: 'head' }]
    },
  },
}

export default defineConfig({
  plugins: [react(), preload],
  server: { proxy: { '/api': 'http://localhost:8000' } },
})
